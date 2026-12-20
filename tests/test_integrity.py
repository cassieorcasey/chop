from pathlib import Path
import json, sys, csv
import pytest
from PIL import Image
from benchmarks import run
from src import optimizer
from src.encoder import (
    EncoderConfig,
    encode_webp,
    ReferenceImage,
    load_reference,
    decode,
)
from src.processor import ProcessingOptions, process_image
from src.quality import evaluate


def test_metadata(tmp_path: Path) -> None:
    p = tmp_path / "source.webp"
    out = tmp_path / "dest.webp"
    exif = Image.Exif()
    exif[256] = 100
    exif[257] = 200
    exif[274] = 6
    im = Image.new("RGB", (100, 200))
    im.save(p, exif=exif, xmp=b"<x/>", lossless=True)
    process_image(
        p, out, ProcessingOptions(mode="lossless", max_width=50, if_not_smaller="keep")
    )
    image = decode(out)
    assert image.size == (50, 25)
    assert image.info["xmp"] == b"<x/>"
    assert (
        image.getexif()[256] == 50
        and image.getexif()[257] == 25
        and 274 not in image.getexif()
    )
    process_image(
        p,
        out,
        ProcessingOptions(mode="lossless", metadata="strip", if_not_smaller="keep"),
    )
    assert not {"exif", "xmp"}.intersection(decode(out).info)


def test_bad_candidate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "a.bmp"
    dst = tmp_path / "b.webp"
    Image.effect_noise((90, 90), 80).convert("RGB").save(src)

    def damaged(ref: ReferenceImage, profile: EncoderConfig, path: Path) -> int:
        if profile.quality == 80:
            Image.new("RGB", ref.raster.size).save(path, lossless=True)
            return path.stat().st_size
        if profile.quality == 100:
            raise OSError("unavailable")
        return encode_webp(ref, profile, path)

    monkeypatch.setattr(optimizer, "encode_webp", damaged)
    result = process_image(
        src,
        dst,
        ProcessingOptions(mode="lossless", effort="max", if_not_smaller="keep"),
    )
    assert result.attempts[1]["bytes"] < result.output_bytes
    assert result.attempts[1]["reason"] == "pixel_mismatch"
    assert result.attempts[2]["reason"] == "encode_failed"
    assert evaluate(load_reference(src), dst, "lossless").passed


def test_corrupt_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dataset = tmp_path / "inputs"
    dataset.mkdir()
    src = dataset / "bad.png"
    src.write_bytes(b"invalid")
    manifest = dataset / "manifest.csv"
    manifest.write_text(
        "image_id,path,category,tags,split,sha256,format,width,height,has_alpha,has_icc,orientation,license\na,bad.png,photo,test,calibration,"
        + run.digest(src)
        + ",PNG,10,10,false,false,1,fixture\n"
    )
    output = tmp_path / "report"
    monkeypatch.setattr(
        sys,
        "argv",
        ["run", "--smoke", "--manifest", str(manifest), "--output", str(output)],
    )
    assert run.main() == 1
    with (output / "candidates.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2 and all(r["reason_code"] == "decode_failed" for r in rows)
    assert json.loads((output / "run.json").read_bytes())["status"] == "failed"
