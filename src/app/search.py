from dataclasses import dataclass
from typing import Literal, cast

from src.contracts.models import (
    GalleryFilters,
    IndexedImageRecord,
    SearchHit,
    SearchPage,
)
from src.contracts.ports import SearchRepository, SemanticEmbedder

RRF_K = 60
FETCH_MULTIPLIER = 5
MatchedSource = Literal["fts5", "vector", "hybrid", "recent_browse"]


@dataclass(frozen=True)
class _RankedHash:
    sha256: str
    score: float
    source: MatchedSource


class HybridSearchService:
    def __init__(
        self, repository: SearchRepository, embedder: SemanticEmbedder | None = None
    ) -> None:
        self._repository = repository
        self._embedder = embedder

    def search(
        self, query: str, filters: GalleryFilters, limit: int, offset: int
    ) -> SearchPage:
        if limit <= 0:
            raise ValueError("limit must be positive")
        if offset < 0:
            raise ValueError("offset must be non-negative")
        normalized = query.strip()
        if not normalized:
            return self._recent_page(filters, limit, offset)
        fetch = offset + limit * FETCH_MULTIPLIER
        fts_hits = self._repository.search_fts(normalized, filters, fetch, 0)
        vector_hits = self._vector_hits(normalized, filters, fetch)
        ranked = self._fuse(fts_hits, vector_hits)
        records = self._repository.get_records_by_sha256_list(
            [item.sha256 for item in ranked], filters
        )
        by_sha: dict[str, list[IndexedImageRecord]] = {}
        for record in records:
            by_sha.setdefault(record.sha256, []).append(record)
        hits: list[SearchHit] = []
        for item in ranked:
            for record in by_sha.get(item.sha256, []):
                hits.append(
                    SearchHit(
                        record=record,
                        relevance_score=item.score,
                        matched_source=item.source,
                    )
                )
        return SearchPage(
            query=normalized,
            hits=tuple(hits[offset : offset + limit]),
            limit=limit,
            offset=offset,
        )

    def _recent_page(
        self, filters: GalleryFilters, limit: int, offset: int
    ) -> SearchPage:
        recent = self._repository.list_recent(filters, limit, offset)
        hits = tuple(
            SearchHit(
                record=record,
                relevance_score=1.0,
                matched_source="recent_browse",
            )
            for record in recent
        )
        return SearchPage(query="", hits=hits, limit=limit, offset=offset)

    def _vector_hits(
        self, query: str, filters: GalleryFilters, fetch: int
    ) -> list[tuple[str, float]]:
        if self._embedder is None or not self._embedder.is_available:
            return []
        try:
            vector = self._embedder.embed_query(query)
        except (OSError, RuntimeError, ValueError):
            return []
        hits = self._repository.search_vector(
            vector, self._embedder.model_version, filters, fetch, 0
        )
        return [(hit.sha256, hit.score) for hit in hits]

    def _fuse(
        self,
        fts_hits: list[SearchHit],
        vector_hits: list[tuple[str, float]],
    ) -> list[_RankedHash]:
        scores: dict[str, float] = {}
        sources: dict[str, set[str]] = {}
        for rank, hit in enumerate(fts_hits, start=1):
            sha256 = hit.record.sha256
            scores[sha256] = scores.get(sha256, 0.0) + 1.0 / (RRF_K + rank)
            sources.setdefault(sha256, set()).add("fts5")
        for rank, (sha256, _) in enumerate(vector_hits, start=1):
            scores[sha256] = scores.get(sha256, 0.0) + 1.0 / (RRF_K + rank)
            sources.setdefault(sha256, set()).add("vector")
        if not scores:
            return []
        maximum = max(scores.values())
        ranked: list[_RankedHash] = []
        for sha256, raw in scores.items():
            matched = sources[sha256]
            if len(matched) > 1:
                source: MatchedSource = "hybrid"
            else:
                source = cast(MatchedSource, next(iter(matched)))
            ranked.append(
                _RankedHash(
                    sha256=sha256,
                    score=min(1.0, max(0.0, raw / maximum)),
                    source=source,
                )
            )
        ranked.sort(key=lambda item: (-item.score, item.sha256))
        return ranked
