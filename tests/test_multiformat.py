import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from benchmarks.run import ROOT, grid
from PIL import Image, ImageCms
from src.cli import main
from src.codecs import REGISTRY, eligible, jxl, normalize, probe
from src.codecs.base import (
    AvifConfig,
    CandidateConfig,
    DecodedCandidate,
    JpegConfig,
    JxlConfig,
    PngConfig,
)
from src.encoder import load_reference
from src.processor import ProcessingOptions, ProcessingResult, process_image
from src.quality import evaluate
from src.search import candidates, describe, rank

from src import batch


def test_grid() -> None:
    cfg = json.loads((ROOT / "config-multiformat.json").read_bytes())
    items = grid(cfg, False)
    assert len(items) == len(set(items.values())) == 89
    assert [
        len(grid(cfg, False, n)) for n in ("webp", "jpeg", "png", "avif", "jxl")
    ] == [39, 8, 4, 20, 18]
    assert normalize("jpg") == "jpeg"
    assert len(grid(cfg, True)) == 7
    assert "avif" not in eligible("auto", "lossless", "web")[0]
    assert "jxl" not in eligible("auto", "visual", "archive")[0]


@pytest.mark.parametrize(
    "name,mode,p",
    [
        ("jpeg", "lossless", JpegConfig()),
        ("jpeg", "visual", JpegConfig(101)),
        ("jpeg", "visual", PngConfig()),
        ("avif", "lossless", AvifConfig(100)),
        ("png", "lossless", PngConfig(10)),
        ("jxl", "visual", JxlConfig(-1)),
    ],
)
def test_invalid(name: str, mode: str, p: object) -> None:
    with pytest.raises(ValueError):
        CandidateConfig(name, mode, p)


@pytest.mark.parametrize("name", ["jpeg", "png", "avif", "webp", "jxl"])
def test_round_trip(name: str, tmp_path: Path) -> None:
    cap = probe(name)
    if not cap.available:
        pytest.skip(cap.reason)
    src = tmp_path / "x.webp"
    im = Image.new("RGBA", (80, 64), (121, 121, 121, 255))
    if name in ("png", "webp", "jxl"):
        im.putpixel((1, 2), (2, 3, 4, 0))
        im.putpixel((0, 0), (102, 110, 220, 120))
    exif = Image.Exif()
    exif[274] = 6
    exif[305] = "chop"
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    im.save(src, lossless=True, exact=True, icc_profile=icc, exif=exif, xmp=b"<x/>")
    options = ProcessingOptions(
        mode="visual" if not cap.can_lossless else "lossless",
        requested_format=name,
        if_not_smaller="keep",
        effort="fast",
    )
    dest = tmp_path / ("out" + cap.extension)
    result = process_image(src, dest, options)
    assert result.format_id == name and dest.stat().st_size == result.output_bytes
    checked = REGISTRY[name].decode(dest)
    assert checked.format_id == name and checked.raster.size == (64, 80)
    assert evaluate(
        load_reference(src), checked, options.mode, expected_format=name
    ).passed
    assert not evaluate(
        load_reference(src), DecodedCandidate(checked.raster, name, 2), options.mode
    ).passed
    assert not evaluate(
        load_reference(src), checked, options.mode, expected_format="other"
    ).passed
    if name == "png":
        assert checked.raster.getpixel((61, 1)) == (2, 3, 4, 0)
        with pytest.raises(ValueError):
            REGISTRY["jpeg"].decode(dest)


def test_transparency(tmp_path: Path) -> None:
    src = tmp_path / "x.png"
    dst = tmp_path / "x.jpg"
    Image.new("RGBA", (32, 32), (255, 0, 0, 128)).save(src)
    dst.write_bytes(b"previous")
    with pytest.raises(ValueError, match="codec_incompatible"):
        process_image(
            src, dst, ProcessingOptions(requested_format="jpeg", mode="visual")
        )
    assert dst.read_bytes() == b"previous"
    result = process_image(
        src,
        tmp_path / "out.png",
        ProcessingOptions(requested_format="png", mode="visual", if_not_smaller="keep"),
    )
    assert all(r["mode"] == "lossless" for r in result.attempts)


def test_nested_budgets(tmp_path: Path) -> None:
    names = ("jpeg", "png", "webp", "avif")
    sets = []
    for effort, budget in [("fast", 6), ("balanced", 12), ("max", 36)]:
        profiles, n = candidates(names, "visual", effort, True)
        assert len(set(profiles)) == n == budget
        assert {p.format_id for p in profiles} == set(names) and any(
            p.lossless for p in profiles
        )
        sets.append(set(profiles))
    assert sets[0] < sets[1] < sets[2]
    p = tmp_path / "source.png"
    Image.new("RGB", (1, 1), "blue").save(p)
    f = describe(load_reference(p))
    assert f == describe(load_reference(p))
    assert rank(profiles, f) == rank(profiles, f)
    out = tmp_path / "out.jpg"
    result = process_image(
        p,
        out,
        ProcessingOptions(
            requested_format="auto",
            strategy="adaptive",
            mode="visual",
            if_not_smaller="keep",
        ),
    )
    assert result.format_id in ("png", "webp")
    assert result.output_bytes == min(
        r["bytes"] for r in result.attempts if r["status"] == "passed"
    )


def test_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--list-formats"]) == 0
    assert "jxl" in capsys.readouterr().out
    (tmp_path / "a.bmp").touch()
    base = ["-i", str(tmp_path), "-o", str(tmp_path / "out")]
    for args in [
        ["--format", "png"],
        ["--format", "jpg", "--mode", "lossless"],
        ["--format", "avif", "--mode", "lossless"],
        ["--strategy", "adaptive", "--mode", "visual"],
    ]:
        with pytest.raises(SystemExit) as e:
            main(base + args)
        assert e.value.code == 2
    with (
        patch.object(batch, "process_image") as call,
        patch.object(batch, "ProcessPoolExecutor") as pool,
        patch.object(Path, "mkdir") as mkdir,
    ):
        assert (
            main(
                base
                + [
                    "--mode",
                    "visual",
                    "--format",
                    "auto",
                    "--dry-run",
                    "--report-json",
                    str(tmp_path / "r.json"),
                ]
            )
            == 0
        )
        assert "a.jpg, a.png, a.webp" in capsys.readouterr().out
        call.assert_not_called()
        pool.assert_not_called()
        mkdir.assert_not_called()
    with pytest.raises(SystemExit):
        main(
            base
            + [
                "--mode",
                "visual",
                "--format",
                "auto",
                "--report-json",
                str(tmp_path / "out/a.jpg/r.json"),
            ]
        )
    assert not (tmp_path / "out").exists()


def test_collisions(tmp_path: Path) -> None:
    out = tmp_path / "out"
    (tmp_path / "x.jpg").touch()
    (tmp_path / "X.png").touch()
    (tmp_path / "z.png").mkdir()
    (tmp_path / "z.png/a.bmp").touch()
    (tmp_path / "z.bmp").touch()
    assert (
        batch.plan_batch(
            tmp_path, out, "skip", True, ("jpeg", "png", "webp")
        ).conflict_count
        == 4
    )


@pytest.mark.parametrize("policy", ["skip", "error", "replace"])
def test_alternative(tmp_path: Path, policy: str) -> None:
    p = tmp_path / "file.png"
    Image.new("RGB", (48, 48)).save(p)
    out = tmp_path / "out"
    out.mkdir()
    alt = out / "file.jpg"
    alt.write_bytes(b"old")
    options = ProcessingOptions(
        mode="visual", requested_format="auto", if_not_smaller="keep", effort="fast"
    )
    job = batch.ImageJob(p, alt, alternatives=(out / "file.png", out / "file.webp"))
    result = batch._run_job(job, options, policy)
    if policy == "replace":
        assert result.format_id != "jpeg"
        assert result.destination.exists()
    else:
        assert result.status == ("skipped" if policy == "skip" else "conflict")
    assert alt.read_bytes() == b"old"


def test_race(tmp_path: Path) -> None:
    p = tmp_path / "a.bmp"
    Image.new("RGB", (32, 32)).save(p)
    target = tmp_path / "a.png"
    other = tmp_path / "a.webp"
    job = batch.ImageJob(p, target, alternatives=(other,))
    options = ProcessingOptions(
        mode="lossless", requested_format="auto", if_not_smaller="keep"
    )

    def concurrent(src: Path, dest: Path, opt: ProcessingOptions) -> ProcessingResult:
        result = process_image(src, dest, opt)
        other.write_bytes(b"racer")
        return result

    with patch.object(batch, "process_image", side_effect=concurrent):
        assert batch._run_job(job, options, "skip").status == "skipped"
    assert other.read_bytes() == b"racer" and not target.exists()
    assert not list(tmp_path.glob("*.chop-lock"))
    with batch.stem_lock(job):
        fail = batch._run_job(job, options, "replace")
        assert "target_conflict" in fail.message


def test_timeout(tmp_path: Path) -> None:
    src = tmp_path / "x.png"
    Image.new("RGB", (20, 10)).save(src)
    a = jxl.JXL()
    with (
        patch.object(jxl, "binary", return_value="cjxl"),
        patch.object(
            subprocess, "run", side_effect=subprocess.TimeoutExpired("cjxl", 120)
        ) as runner,
        pytest.raises(TimeoutError, match="encode_timeout"),
    ):
        a.encode(
            load_reference(src),
            CandidateConfig("jxl", "lossless", JxlConfig()),
            tmp_path / "a.jxl",
        )
    assert runner.call_args.kwargs["shell"] is False and a.log[-1]["timeout"]
    assert list(tmp_path.iterdir()) == [src]


def test_schema(tmp_path: Path) -> None:
    src = tmp_path / "images"
    src.mkdir()
    Image.new("RGB", (64, 64), "gray").save(src / "a.png")
    out = src / "out"
    path = tmp_path / "report.json"
    args = [
        "-i",
        str(src),
        "-o",
        str(out),
        "--mode",
        "visual",
        "--format",
        "auto",
        "--strategy",
        "adaptive",
        "--if-not-smaller",
        "keep",
        "--report-json",
        str(path),
    ]
    assert main(args) == 0
    data = json.loads(path.read_bytes())
    r = data["items"][0]
    assert data["schema_version"] == 2 and r["format_id"] in REGISTRY
    assert (out / r["destination"]).stat().st_size == r["output_bytes"]
    assert r["candidate_count"] <= r["candidate_budget"] and r["features"]
    assert r["destination"] in r["possible_destinations"]
    assert main(args + ["--existing", "error"]) == 1
    assert json.loads(path.read_bytes())["items"][0]["reason_code"] == "target_exists"
