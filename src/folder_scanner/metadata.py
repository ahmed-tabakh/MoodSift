import re
from pathlib import Path

from src.contracts.models import AnalysisError, MetadataOnlyAnalysis, SceneTag, TagSource

TOKEN_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9]{2,}")
MAX_METADATA_TAGS = 8


def _tokens(value: str) -> list[str]:
    return [token.lower()[:64] for token in TOKEN_PATTERN.findall(value)]


def extract_metadata_tags(path: Path, width: int, height: int) -> tuple[SceneTag, ...]:
    tags: list[str] = []
    for token in [*_tokens(path.stem), *_tokens(path.parent.name)]:
        if token not in tags:
            tags.append(token)
        if len(tags) == MAX_METADATA_TAGS:
            break
    if width > height:
        orientation = "landscape"
    elif height > width:
        orientation = "portrait"
    else:
        orientation = "square"
    if orientation not in tags:
        tags.append(orientation)
    return tuple(SceneTag(tag=tag, score=1.0) for tag in tags[:MAX_METADATA_TAGS])


def metadata_sources(path: Path) -> tuple[TagSource, ...]:
    sources: list[TagSource] = [TagSource.FILENAME, TagSource.DIMENSIONS]
    if path.parent.name:
        sources.insert(1, TagSource.FOLDER)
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
