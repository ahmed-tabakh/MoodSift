import json
from pathlib import Path

from PIL import Image

from src.contracts.models import AnalysisError, VisionAnalysisFailed, VisionAnalysisSuccess
from src.vision_mirage.adapter import MirageVisionIndexer

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


class FakeClient:
    def __init__(self, payload: object) -> None:
        self._payload = payload

    def analyze(self, image_path: str) -> object:
        return self._payload


def make_image(tmp_path: Path) -> Path:
    path = tmp_path / "image.png"
    Image.new("RGB", (8, 8), (200, 30, 30)).save(path)
    return path


def test_transforms_real_mirage_shape(tmp_path: Path) -> None:
    payload = json.loads((FIXTURES / "mirage_red.json").read_text(encoding="utf-8"))
    indexer = MirageVisionIndexer(client=FakeClient(payload))
    result = indexer.analyze_image(make_image(tmp_path))
    assert isinstance(result, VisionAnalysisSuccess)
    assert result.objects[0].label == "red background"
    assert result.objects[0].bbox.x1 == 9.0
    assert result.objects[0].bbox.x2 == 990.0
    assert {tag.tag for tag in result.scene_tags} >= {"red", "abstract"}
    assert "red background" in result.reasoning


def test_sanitizes_nan_ind(tmp_path: Path) -> None:
    payload = (
        '{"reasoning":"a test","objects":[{"name":"test","bbox":[0,0,10,10],'
        '"score":-nan(ind)}]}'
    )
    indexer = MirageVisionIndexer(client=FakeClient(payload))
    result = indexer.analyze_image(make_image(tmp_path))
    assert isinstance(result, VisionAnalysisSuccess)
    assert result.objects[0].score == 0.0


def test_invalid_json_returns_failure(tmp_path: Path) -> None:
    indexer = MirageVisionIndexer(client=FakeClient("{"))
    result = indexer.analyze_image(make_image(tmp_path))
    assert isinstance(result, VisionAnalysisFailed)
    assert result.error == AnalysisError.INVALID_JSON


def test_schema_mismatch_returns_failure(tmp_path: Path) -> None:
    indexer = MirageVisionIndexer(
        client=FakeClient({"scene_tags": "not-a-list", "reasoning": "x"})
    )
    result = indexer.analyze_image(make_image(tmp_path))
    assert isinstance(result, VisionAnalysisFailed)
    assert result.error == AnalysisError.SCHEMA_MISMATCH


def test_scene_tags_flatten_lists_and_drop_metadata_keys(tmp_path: Path) -> None:
    payload = {
        "reasoning": "calm alpine lake",
        "scene": {
            "setting": ["outdoor"],
            "time_of_day": "Sunset",
            "lighting": ["Golden Hour"],
            "mood": ["Calm", "calm", "Serene"],
            "colors": ["Blue", {"label": "Teal"}],
        },
    }
    indexer = MirageVisionIndexer(client=FakeClient(payload))
    result = indexer.analyze_image(make_image(tmp_path))
    assert isinstance(result, VisionAnalysisSuccess)
    tags = [tag.tag for tag in result.scene_tags]
    assert tags.count("calm") == 1
    assert {"outdoor", "sunset", "golden hour", "serene", "blue", "teal"} <= set(tags)
    assert {"setting", "time_of_day", "lighting"} & set(tags) == set()


def test_scene_tags_accept_plain_list(tmp_path: Path) -> None:
    payload = {"reasoning": "x", "scene": ["Forest", "MIST", "forest"]}
    indexer = MirageVisionIndexer(client=FakeClient(payload))
    result = indexer.analyze_image(make_image(tmp_path))
    assert isinstance(result, VisionAnalysisSuccess)
    assert [tag.tag for tag in result.scene_tags] == ["forest", "mist"]


def test_missing_file_returns_failure(tmp_path: Path) -> None:
    indexer = MirageVisionIndexer(client=FakeClient({}))
    result = indexer.analyze_image(tmp_path / "missing.png")
    assert isinstance(result, VisionAnalysisFailed)
    assert result.error == AnalysisError.FILE_NOT_FOUND


def test_skips_objects_with_malformed_bbox(tmp_path: Path) -> None:
    payload = {
        "reasoning": "a test",
        "objects": [
            {"name": "broken", "bbox": ["a", "b", "c", "d"], "score": 0.5},
            {"name": "valid", "bbox": [0, 0, 10, 10], "score": 0.5},
        ],
    }
    indexer = MirageVisionIndexer(client=FakeClient(payload))
    result = indexer.analyze_image(make_image(tmp_path))
    assert isinstance(result, VisionAnalysisSuccess)
    assert [item.label for item in result.objects] == ["valid"]
