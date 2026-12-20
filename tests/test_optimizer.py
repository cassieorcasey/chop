from pathlib import Path
import pytest
from PIL import Image
from src import optimizer
from src.processor import ProcessingOptions, process_image
from src.batch import _run_job, ImageJob


def test_presets() -> None:
    assert [
        len(set(optimizer.presets("visual", e))) for e in ("fast", "balanced", "max")
    ] == [3, 6, 17]


def test_search(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "im.bmp"
    dst = tmp_path / "im.webp"
    Image.new("RGB", (40, 40), "red").save(src)
    opt = ProcessingOptions(mode="lossless")
    result = process_image(src, dst, opt)
    assert result.attempts[0]["selected"]
    old = dst.read_bytes()

    def fail(*args: object) -> int:
        raise OSError("encode")

    monkeypatch.setattr(optimizer, "encode_webp", fail)
    with pytest.raises(ValueError, match="encode_failed"):
        process_image(src, dst, opt)
    assert dst.read_bytes() == old
    assert len(list(tmp_path.iterdir())) == 2


def test_skip(tmp_path: Path) -> None:
    src = tmp_path / "a.webp"
    dst = tmp_path / "out.webp"
    Image.new("RGB", (1, 1)).save(src, lossless=True, quality=50, method=4)
    result = _run_job(ImageJob(src, dst), ProcessingOptions(mode="visual"), "replace")
    assert result.reason == "not_smaller" and not dst.exists()
