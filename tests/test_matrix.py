import csv
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from benchmarks import run
from benchmarks.strategies import aggregate
from PIL import Image
from src.cli import main
from src.codecs import probe
from src.codecs.base import CandidateConfig, JpegConfig
from src.encoder import load_reference
from src.optimizer import SearchFailure
from src.processor import ProcessingOptions, process_image
from src.quality import QualityThresholds


def test_measure_transparent(tmp_path: Path) -> None:
    src = tmp_path / "transparent.png"
    Image.new("RGBA", (4, 4), (230, 15, 125, 1)).save(src)
    out = tmp_path / "image.jpg"
    result = run.measure(
        load_reference(src),
        CandidateConfig("jpeg", "visual", JpegConfig()),
        out,
        QualityThresholds(),
    )
    assert result["status"] == "not_applicable" and not out.exists()


def test_matrix_smoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "dataset"
    data.mkdir()
    im = data / "frame.png"
    Image.new("RGBA", (9, 9), (12, 34, 56, 120)).save(im)
    manifest = data / "manifest.csv"
    manifest.write_text(
        "image_id,path,category,tags,split,sha256,format,width,height,has_alpha,has_icc,orientation,license\na,frame.png,alpha,synthetic,calibration,"
        + run.digest(im)
        + ",PNG,9,9,true,false,1,test\n"
    )
    out = tmp_path / "report"
    args = [
        "run",
        "--manifest",
        str(manifest),
        "--config",
        str(run.ROOT / "config-multiformat.json"),
        "--smoke",
        "--output",
        str(out),
    ]
    monkeypatch.setattr(sys, "argv", args)
    assert run.main() == 0
    with (out / "candidates.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 7
    assert all(r["repetition"] == "1" for r in rows)
    result = json.loads((out / "results.json").read_bytes())
    assert result["summary"]["lossless_png"]["paired"] == 1
    assert result["summary"]["visual_jpeg"]["valid"] == 0
    assert result["statuses"]["not_applicable"] >= 1
    assert (out / "charts/lossless-pareto.png").exists()
    assert json.loads((out / "run.json").read_bytes())["manifest_sha256"] == run.digest(
        manifest
    )


def test_no_backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHOP_CJXL", str(tmp_path / "missing.exe"))
    probe.cache_clear()
    try:
        (tmp_path / "a.png").touch()
        report = tmp_path / "r.json"
        args = [
            "-i",
            str(tmp_path),
            "-o",
            str(tmp_path / "out"),
            "--mode",
            "lossless",
            "--format",
            "jxl",
            "--report-json",
            str(report),
        ]
        assert main(args) == 1
        data = json.loads(report.read_bytes())
        assert data["items"][0]["reason_code"] == "codec_unavailable"
        assert not data["codec_availability"]["jxl"]["available"]
        assert not (tmp_path / "out").exists()
    finally:
        probe.cache_clear()


def test_failed_publication(tmp_path: Path) -> None:
    src = tmp_path / "x.bmp"
    Image.new("RGB", (32, 32)).save(src)
    dest = tmp_path / "old.png"
    dest.write_bytes(b"old")
    assert probe("png", True).available
    with (
        patch("src.codecs.png.PNG.encode", side_effect=OSError("failed")),
        pytest.raises(SearchFailure) as caught,
    ):
        process_image(
            src, dest, ProcessingOptions(mode="lossless", requested_format="png")
        )
    assert len(caught.value.attempts) == 3 and all(
        a["status"] == "error" for a in caught.value.attempts
    )
    assert dest.read_bytes() == b"old"
    assert set(tmp_path.iterdir()) == {src, dest}


def test_aggregate_pairs() -> None:
    rows = []
    for name, size, count in (
        ("webp", 100, 5),
        ("exhaustive", 90, 12),
        ("adaptive", 91, 6),
    ):
        entry = dict(bytes=size, format="webp", sha256="stable", count=count, seconds=1)
        files = {"a": entry}
        if name == "webp":
            files["b"] = entry
        rows.append(
            dict(
                mode="visual",
                strategy=name,
                files=files,
                seconds=2,
                peak_rss_bytes=42,
                throughput=1,
            )
        )
    result = aggregate(rows, 2)["visual"]
    assert result["exhaustive"]["pairs"] == 1
    assert result["exhaustive"]["saving_pct"] == pytest.approx(10)
    assert (
        result["adaptive"]["attempt_reduction_pct"] == 50
        and result["adaptive"]["coverage"] == 0.5
    )
