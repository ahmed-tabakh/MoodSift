import re
from pathlib import Path

from src.contracts.models import AnalysisError, MetadataOnlyAnalysis, SceneTag, TagSource

TOKEN_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9]{2,}")
STOPWORDS = frozenset(
    {
        "image",
        "img",
        "dsc",
        "screenshot",
        "wallpaper",
        "photo",
        "pic",
        "untitled",
    }
)
MAX_METADATA_TAGS = 8


def _tokens(value: str) -> list[str]:
    tokens: list[str] = []
    for match in TOKEN_PATTERN.findall(value):
        token = match.lower()[:64]
        if token.isdigit() or token in STOPWORDS:
            continue
        tokens.append(token)
    return tokens


def extract_metadata_tags(path: Path, width: int, height: int) -> tuple[SceneTag, ...]:
    tags: list[str] = []
    for token in [*_tokens(path.stem), *_tokens(path.parent.name)]:
        if token not in tags:
            tags.append(token)
        if len(tags) == MAX_METADATA_TAGS:
            break
    return tuple(SceneTag(tag=tag, score=1.0) for tag in tags[:MAX_METADATA_TAGS])


def metadata_sources(path: Path) -> tuple[TagSource, ...]:
    sources: list[TagSource] = [TagSource.FILENAME]
    if path.parent.name:
        sources.append(TagSource.FOLDER)
    return tuple(sources)


def build_metadata_analysis(
    path: Path,
    width: int,
    height: int,
    fallback_reason: AnalysisError,
) -> MetadataOnlyAnalysis:
    tags = extract_metadata_tags(path, width, height)
    sources = metadata_sources(path)
    if not tags:
        tags = (SceneTag(tag="untagged", score=0.0),)
        sources = (*sources, TagSource.NO_TAGS)
    return MetadataOnlyAnalysis(
        scene_tags=tags,
        sources=sources,
        fallback_reason=fallback_reason,
    )
