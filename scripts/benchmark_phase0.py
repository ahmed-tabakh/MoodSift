import argparse
import math
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal
from uuid import uuid4

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from src.color_extractor.buckets import classify_color
from src.color_extractor.extractor import PillowColorExtractor
from src.contracts.models import (
    AnalysisError,
    BrightnessLevel,
    ColorProfile,
    EmbeddingRecord,
    GalleryFilters,
    IndexedImageRecord,
    LibraryRoot,
    MetadataOnlyAnalysis,
    SaturationLevel,
    SceneTag,
    StoredAnalysis,
    TagSource,
    TemperatureLevel,
    VisionAnalysisSuccess,
)
from src.contracts.ports import SemanticEmbedder, VisionIndexer
from src.folder_scanner.geometry import classify_orientation, classify_resolution
from src.folder_scanner.metadata import build_metadata_analysis, extract_metadata_tags
from src.folder_scanner.scanner import (
    file_mtime_ms,
    iter_image_paths,
    read_image_dimensions,
    sha256_file,
)
from src.sqlite_index.repository import SqliteSearchRepository
from src.vision_mirage.adapter import MirageVisionIndexer

RRF_K = 60
SUCCESS_LIMIT = 10
SEARCH_LATENCY_LIMIT_MS = 300.0
INDEX_LATENCY_LIMIT_MS = 3000.0
SUCCESS_THRESHOLD = 0.70
MRR_THRESHOLD = 0.50


class BenchmarkQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    category: Literal["scene", "object", "color", "metadata"]
    relevant_sha256: tuple[str, ...] = Field(min_length=1)
    filters: GalleryFilters = Field(default_factory=GalleryFilters)


class BenchmarkDataset(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    queries: tuple[BenchmarkQuery, ...] = Field(min_length=1)


class IndexStats(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    image_count: int
    fallback_count: int
    malformed_json_count: int
    embedding_failure_count: int
    p95_index_ms: float
    fallback_rate: float


class PipelineReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    available: bool
    success_at_10: float
    mrr: float
    p95_search_ms: float
    query_count: int


class BenchmarkReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    device: str
    image_count: int
    query_count: int
    fallback_rate: float
    malformed_json_count: int
    embedding_failure_count: int
    p95_index_ms: float
    synthetic_rows: int
    synthetic_10k_p95_ms: float
    pipelines: tuple[PipelineReport, ...]
    gate_passed: bool | None = None
    gate_failures: tuple[str, ...] = ()


def p95(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[index]


def filters_for(query: BenchmarkQuery) -> GalleryFilters:
    if query.filters.favorites_only or query.filters.brightness or query.filters.temperature:
        return query.filters
    text = query.text.lower()
    brightness = None
    if "dark" in text:
        brightness = BrightnessLevel.DARK
    elif "bright" in text:
        brightness = BrightnessLevel.BRIGHT
    temperature = None
    if "warm" in text:
        temperature = TemperatureLevel.WARM
    elif "cool" in text:
        temperature = TemperatureLevel.COOL
    return GalleryFilters(brightness=brightness, temperature=temperature)


def matches_filters(record: IndexedImageRecord, filters: GalleryFilters) -> bool:
    if filters.favorites_only and not record.is_favorite:
        return False
    color = record.color
    if filters.brightness is None and filters.temperature is None:
        return True
    if not isinstance(color, ColorProfile):
        return False
    brightness_ok = filters.brightness is None or color.brightness == filters.brightness
    temperature_ok = filters.temperature is None or color.temperature == filters.temperature
    return brightness_ok and temperature_ok


def retrieve_filename(
    query: BenchmarkQuery, records: Sequence[IndexedImageRecord], limit: int
) -> list[str]:
    tokens = [token for token in query.text.lower().split() if token]
    filters = filters_for(query)
    scored: list[tuple[int, int, str]] = []
    for record in records:
        if not matches_filters(record, filters):
            continue
        path = record.file_path.lower()
        score = sum(1 for token in tokens if token in path)
        if score > 0:
            scored.append((score, record.indexed_at_ms, record.sha256))
    scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
    return [sha256 for _, _, sha256 in scored[:limit]]


def retrieve_fts(
    query: BenchmarkQuery, repository: SqliteSearchRepository, limit: int
) -> list[str]:
    hits = repository.search_fts(query.text, filters_for(query), limit, 0)
    return [hit.record.sha256 for hit in hits]


def retrieve_clip(
    query: BenchmarkQuery,
    repository: SqliteSearchRepository,
    embedder: SemanticEmbedder | None,
    limit: int,
) -> list[str]:
    if embedder is None or not embedder.is_available:
        return []
    vector = embedder.embed_query(query.text)
    hits = repository.search_vector(vector, embedder.model_version, filters_for(query), limit, 0)
    return [hit.sha256 for hit in hits]


def retrieve_hybrid(
    query: BenchmarkQuery,
    repository: SqliteSearchRepository,
    embedder: SemanticEmbedder | None,
    limit: int,
) -> list[str]:
    filters = filters_for(query)
    fts_hits = repository.search_fts(query.text, filters, limit * 5, 0)
    vector_hits = []
    if embedder is not None and embedder.is_available:
        vector = embedder.embed_query(query.text)
        vector_hits = repository.search_vector(
            vector, embedder.model_version, filters, limit * 5, 0
        )
    scores: dict[str, float] = {}
    for rank, fts_hit in enumerate(fts_hits, start=1):
        sha256 = fts_hit.record.sha256
        scores[sha256] = scores.get(sha256, 0.0) + 1.0 / (RRF_K + rank)
    for rank, vector_hit in enumerate(vector_hits, start=1):
        scores[vector_hit.sha256] = scores.get(vector_hit.sha256, 0.0) + 1.0 / (
            RRF_K + rank
        )
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return [sha256 for sha256, _ in ordered[:limit]]


def evaluate(
    name: str,
    retrieve: Callable[[BenchmarkQuery], list[str]],
    queries: Sequence[BenchmarkQuery],
    available: bool,
) -> PipelineReport:
    if not available:
        return PipelineReport(
            name=name,
            available=False,
            success_at_10=0.0,
            mrr=0.0,
            p95_search_ms=0.0,
            query_count=len(queries),
        )
    successes = 0
    reciprocal = 0.0
    latencies: list[float] = []
    for query in queries:
        start = time.perf_counter()
        shas = retrieve(query)
        latencies.append((time.perf_counter() - start) * 1000.0)
        relevant = set(query.relevant_sha256)
        rank = next(
            (index + 1 for index, sha256 in enumerate(shas[:SUCCESS_LIMIT]) if sha256 in relevant),
            None,
        )
        if rank is not None:
            successes += 1
            reciprocal += 1.0 / rank
    count = len(queries)
    return PipelineReport(
        name=name,
        available=True,
        success_at_10=successes / count,
        mrr=reciprocal / count,
        p95_search_ms=p95(latencies),
        query_count=count,
    )


def index_library(
    images_root: Path,
    repository: SqliteSearchRepository,
    vision: VisionIndexer | None,
    embedder: SemanticEmbedder | None,
    max_images: int,
) -> IndexStats:
    root = LibraryRoot(
        id=uuid4(),
        root_path=str(images_root),
        is_available=True,
        last_scanned_ms=int(time.time() * 1000),
    )
    repository.upsert_root(root)
    paths = list(iter_image_paths(images_root))
    if max_images > 0:
        paths = paths[:max_images]
    fallback_count = 0
    malformed_json_count = 0
    embedding_failure_count = 0
    index_times: list[float] = []
    color_extractor = PillowColorExtractor()
    for index, path in enumerate(paths):
        start = time.perf_counter()
        dimensions = read_image_dimensions(path)
        if dimensions is None:
            continue
        width, height = dimensions
        sha256 = sha256_file(path)
        color = color_extractor.extract_profile(path)
        metadata_tags = extract_metadata_tags(path, width, height)
        analysis: StoredAnalysis = build_metadata_analysis(
            path, width, height, AnalysisError.MODEL_LOAD_FAILED
        )
        if vision is not None and vision.is_available:
            result = vision.analyze_image(path)
            if isinstance(result, VisionAnalysisSuccess):
                analysis = result
                repository.put_cached_analysis(sha256, result)
            else:
                fallback_count += 1
                if result.error in (AnalysisError.INVALID_JSON, AnalysisError.SCHEMA_MISMATCH):
                    malformed_json_count += 1
                analysis = build_metadata_analysis(path, width, height, result.error)
        else:
            fallback_count += 1
        if embedder is not None and embedder.is_available:
            try:
                vector = embedder.embed_image(path)
            except Exception:
                embedding_failure_count += 1
            else:
                repository.put_embedding(
                    EmbeddingRecord(
                        sha256=sha256,
                        model_version=embedder.model_version,
                        dimensions=embedder.dimensions,
                        vector=vector,
                    )
                )
        record = IndexedImageRecord(
            id=uuid4(),
            root_id=root.id,
            sha256=sha256,
            file_path=str(path),
            width=width,
            height=height,
            orientation=classify_orientation(width, height),
            resolution_class=classify_resolution(width, height),
            color_bucket=classify_color(color),
            file_size_bytes=max(1, path.stat().st_size),
            file_mtime_ms=file_mtime_ms(path),
            color=color,
            analysis=analysis,
            metadata_tags=metadata_tags,
            indexed_at_ms=index + 1,
        )
        repository.upsert_record(record)
        index_times.append((time.perf_counter() - start) * 1000.0)
    image_count = len(index_times)
    return IndexStats(
        image_count=image_count,
        fallback_count=fallback_count,
        malformed_json_count=malformed_json_count,
        embedding_failure_count=embedding_failure_count,
        p95_index_ms=p95(index_times),
        fallback_rate=0.0 if image_count == 0 else fallback_count / image_count,
    )


def synthetic_color() -> ColorProfile:
    return ColorProfile(
        dominant_hex="#808080",
        palette_hex=("#808080",),
        brightness=BrightnessLevel.MEDIUM,
        temperature=TemperatureLevel.NEUTRAL,
        saturation=SaturationLevel.MUTED,
    )


def synthetic_analysis() -> MetadataOnlyAnalysis:
    return MetadataOnlyAnalysis(
        scene_tags=(SceneTag(tag="synthetic", score=1.0),),
        sources=(TagSource.FILENAME,),
        fallback_reason=AnalysisError.MODEL_LOAD_FAILED,
    )


def measure_synthetic(repository: SqliteSearchRepository, rows: int) -> float:
    if rows <= 0:
        return 0.0
    root = LibraryRoot(
        id=uuid4(),
        root_path="/synthetic",
        is_available=True,
        last_scanned_ms=0,
    )
    repository.upsert_root(root)
    rng = np.random.default_rng(42)
    for index in range(rows):
        vector = rng.normal(size=512).astype(np.float32)
        vector = vector / np.linalg.norm(vector)
        sha256 = f"{index:064x}"
        repository.put_embedding(
            EmbeddingRecord(
                sha256=sha256,
                model_version="clip-vit-b-32-v1",
                dimensions=512,
                vector=tuple(float(value) for value in vector),
            )
        )
        record = IndexedImageRecord(
            id=uuid4(),
            root_id=root.id,
            sha256=sha256,
            file_path=f"/synthetic/{index:05d}.jpg",
            width=100,
            height=100,
            orientation=classify_orientation(100, 100),
            resolution_class=classify_resolution(100, 100),
            color_bucket=classify_color(synthetic_color()),
            file_size_bytes=1,
            file_mtime_ms=1,
            color=synthetic_color(),
            analysis=synthetic_analysis(),
            metadata_tags=(SceneTag(tag="synthetic", score=1.0),),
            indexed_at_ms=index + 1,
        )
        repository.upsert_record(record)
    query = rng.normal(size=512).astype(np.float32)
    query = query / np.linalg.norm(query)
    query_tuple = tuple(float(value) for value in query)
    latencies: list[float] = []
    for _ in range(10):
        start = time.perf_counter()
        repository.search_vector(
            query_tuple, "clip-vit-b-32-v1", GalleryFilters(), 50, 0
        )
        latencies.append((time.perf_counter() - start) * 1000.0)
    return p95(latencies)


def evaluate_gate(
    pipelines: Sequence[PipelineReport],
    stats: IndexStats,
    synthetic_p95_ms: float,
) -> tuple[bool, tuple[str, ...]]:
    failures: list[str] = []
    hybrid = next((pipeline for pipeline in pipelines if pipeline.name == "hybrid"), None)
    if hybrid is None or not hybrid.available:
        failures.append("hybrid pipeline unavailable")
    else:
        if hybrid.success_at_10 < SUCCESS_THRESHOLD:
            failures.append(f"Success@10 {hybrid.success_at_10:.3f} < {SUCCESS_THRESHOLD:.2f}")
        if hybrid.mrr < MRR_THRESHOLD:
            failures.append(f"MRR {hybrid.mrr:.3f} < {MRR_THRESHOLD:.2f}")
        if hybrid.p95_search_ms > SEARCH_LATENCY_LIMIT_MS:
            failures.append(
                f"p95 search {hybrid.p95_search_ms:.1f}ms > {SEARCH_LATENCY_LIMIT_MS:.0f}ms"
            )
    if synthetic_p95_ms > SEARCH_LATENCY_LIMIT_MS:
        failures.append(
            f"synthetic 10k p95 {synthetic_p95_ms:.1f}ms > {SEARCH_LATENCY_LIMIT_MS:.0f}ms"
        )
    if stats.p95_index_ms > INDEX_LATENCY_LIMIT_MS:
        failures.append(
            f"p95 index {stats.p95_index_ms:.1f}ms > {INDEX_LATENCY_LIMIT_MS:.0f}ms"
        )
    if stats.malformed_json_count != 0:
        failures.append(f"malformed JSON count {stats.malformed_json_count} != 0")
    return (not failures, tuple(failures))


def create_embedder() -> SemanticEmbedder | None:
    try:
        from src.semantic_ranker.embedder import FastEmbedSemanticEmbedder

        embedder = FastEmbedSemanticEmbedder()
    except Exception:
        return None
    return embedder if embedder.is_available else None


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--queries", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("benchmark/results.json"))
    parser.add_argument("--device", default="unknown")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--max-images", type=int, default=0)
    parser.add_argument("--synthetic-rows", type=int, default=10000)
    parser.add_argument("--skip-mirage", action="store_true")
    parser.add_argument("--skip-clip", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    images_root = args.images
    queries_path = args.queries
    output_path = args.output
    if not images_root.is_dir():
        print(f"Images directory not found: {images_root}")
        return 2
    if not queries_path.is_file():
        print(f"Queries file not found: {queries_path}")
        return 2
    if args.dry_run:
        import json
        raw = json.loads(queries_path.read_text(encoding="utf-8"))
        for query in raw.get("queries", []):
            if "relevant_sha256" not in query or len(query["relevant_sha256"]) == 0:
                query["relevant_sha256"] = ["0" * 64]
        dataset = BenchmarkDataset.model_validate(raw)
    else:
        dataset = BenchmarkDataset.model_validate_json(queries_path.read_text(encoding="utf-8"))
    vision = None if args.skip_mirage else MirageVisionIndexer()
    embedder = None if args.skip_clip else create_embedder()
    with tempfile.TemporaryDirectory() as temp_dir:
        repository = SqliteSearchRepository(Path(temp_dir) / "benchmark.sqlite3")
        try:
            stats = index_library(
                images_root,
                repository,
                vision,
                embedder,
                max(0, args.max_images),
            )
            records = repository.list_recent(GalleryFilters(), 100000, 0)
            queries = list(dataset.queries)
            filename = evaluate(
                "filename",
                lambda query: retrieve_filename(query, records, args.limit),
                queries,
                available=True,
            )
            fts5 = evaluate(
                "fts5",
                lambda query: retrieve_fts(query, repository, args.limit),
                queries,
                available=True,
            )
            clip = evaluate(
                "clip",
                lambda query: retrieve_clip(query, repository, embedder, args.limit),
                queries,
                available=embedder is not None,
            )
            hybrid = evaluate(
                "hybrid",
                lambda query: retrieve_hybrid(query, repository, embedder, args.limit),
                queries,
                available=embedder is not None,
            )
            synthetic_p95 = measure_synthetic(repository, args.synthetic_rows)
            pipelines = (filename, fts5, clip, hybrid)
            if args.dry_run:
                gate_passed = None
                gate_failures = ()
            else:
                gate_passed, gate_failures = evaluate_gate(
                    pipelines, stats, synthetic_p95
                )
            report = BenchmarkReport(
                device=args.device,
                image_count=stats.image_count,
                query_count=len(queries),
                fallback_rate=stats.fallback_rate,
                malformed_json_count=stats.malformed_json_count,
                embedding_failure_count=stats.embedding_failure_count,
                p95_index_ms=stats.p95_index_ms,
                synthetic_rows=args.synthetic_rows,
                synthetic_10k_p95_ms=synthetic_p95,
                pipelines=pipelines,
                gate_passed=gate_passed,
                gate_failures=gate_failures,
            )
        finally:
            repository.close()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    print(report.model_dump_json(indent=2))
    if args.dry_run:
        return 0
    return 0 if report.gate_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
