from pathlib import Path
import csv, hashlib, json, sys
import pytest
from PIL import Image
from benchmarks import run
from benchmarks.summarize import stats
from src.cli import main


def test_runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "dataset"
    root.mkdir()
    im = root / "a.png"
    Image.new("RGB", (15, 15), "blue").save(im)
    sha = hashlib.sha256(im.read_bytes()).hexdigest()
    manifest = root / "manifest.csv"
    manifest.write_text(
        "image_id,path,category,tags,split,sha256,format,width,height,has_alpha,has_icc,orientation,license\na,a.png,photo,test,calibration,"
        + sha
        + ",PNG,15,15,false,false,1,test\n"
    )
    dest = tmp_path / "out"
    args = ["run", "--smoke", "--manifest", str(manifest), "--output", str(dest)]
    monkeypatch.setattr(sys, "argv", args)
    assert run.main() == 0
    assert run.digest(im) == sha
    with (dest / "candidates.csv").open() as f:
        assert len(list(csv.DictReader(f))) == 2
    assert json.loads((dest / "run.json").read_bytes())["attempts"] == 2
    assert (
        len(run.grid(json.loads((run.ROOT / "config.json").read_bytes()), False)) == 40
    )
    with pytest.raises(SystemExit) as e:
        run.main()
    assert e.value.code == 2
    monkeypatch.setattr(sys, "argv", args[:-1] + [str(tmp_path / "bad")])
    monkeypatch.setattr(
        run,
        "measure",
        lambda *a: dict(
            status="error",
            output_bytes=None,
            input_bytes=1,
            reason_code="encode_failed",
        ),
    )
    assert run.main() == 1
    assert (
        json.loads((tmp_path / "bad" / "run.json").read_bytes())["status"] == "failed"
    )


def test_weights() -> None:
    data = [
        dict(input_bytes=n, lossless=dict(bytes=50, encode_ms=2)) for n in (100, 300)
    ]
    assert stats(data, "lossless")["saving"] == 75


def test_production(tmp_path: Path) -> None:
    root = tmp_path / "images"
    root.mkdir()
    target = root / "out"
    path = tmp_path / "batch.json"
    Image.new("RGB", (60, 100), "black").save(root / "photo.png")
    (root / "bad.png").write_bytes(b"corrupt")
    args = [
        str(root),
        str(target),
        "--mode",
        "lossless",
        "--report-json",
        str(path),
        "--workers",
        "1",
        "--if-not-smaller",
        "keep",
    ]
    assert main(args + ["--dry-run"]) == 0
    assert not path.exists() and not target.exists()
    assert main(args) == 1
    data = json.loads(path.read_bytes())
    assert data["counts"] == dict(success=1, failed=1, skipped=0)
    assert data["items"][1]["output_bytes"] == (target / "photo.webp").stat().st_size
    assert main(args + ["--existing", "skip"]) == 1
    assert json.loads(path.read_bytes())["counts"]["skipped"] == 1
    with pytest.raises(SystemExit):
        main(args + ["--quality", "82"])
