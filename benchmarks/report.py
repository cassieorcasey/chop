"""Summarize a complete fixture run and build a blinded review sheet."""

import argparse
import base64
import csv
import io
from collections import defaultdict
from pathlib import Path
from random import Random
from statistics import median, quantiles

from PIL import Image, ImageOps

from quality import CANDIDATES, composite, digest, encode

Row = dict[str, str]


def read_rows(path: Path) -> list[Row]:
    with path.open(encoding="utf8", newline="") as stream:
        return list(csv.DictReader(stream))


def picture(image: Image.Image, left: int, top: int) -> str:
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    data = base64.b64encode(stream.getvalue()).decode("ascii")
    return (
        f'<div><img class="full" src="data:image/png;base64,{data}" alt="Full image">'
        f'<div class="crop"><img style="margin:-{top}px 0 0 -{left}px" '
        f'src="data:image/png;base64,{data}" alt="Crop"></div></div>'
    )


def review(source: Path, rows: list[Row], output: Path) -> None:
    """Randomize pair order and side while keeping the answer key separate."""
    rng = Random(210)
    rng.shuffle(rows)
    with output.with_suffix(".html").open("x", encoding="utf8") as page, output.with_suffix(".csv").open(
        "x", encoding="utf8", newline=""
    ) as keys:
        page.write("""<!doctype html><meta charset="utf-8"><title>Slice 0.2.1 · Review</title>
<style>body{font:16px system-ui;background:#eee;color:#222;margin:24px}
section{display:flex;gap:24px;align-items:center}article{padding:12px;border-bottom:1px solid #aaa}
.full{width:240px;display:block;margin-bottom:10px}.crop{width:96px;height:96px;overflow:hidden}</style>
<h1>Slice 0.2.1</h1><p>Gunakan zoom 100%. Kiri A, kanan B. Periksa gambar dan potongan
96 × 96 piksel. Catat nomor, A/B/setara dan artefak yang terlihat sebelum membuka kunci.</p>""")
        writer = csv.writer(keys)
        writer.writerow(("pair", "file", "candidate", "reference_side"))
        for index, row in enumerate(rows, 1):
            path = source / row["file"]
            if digest(path) != row["sha256"]:
                raise ValueError(f"source changed: {path}")
            with Image.open(path) as original:
                ref = ImageOps.exif_transpose(original)
            data = encode(ref, row["candidate"])
            if len(data) != int(row["output_bytes"]):
                raise ValueError("encoder build or settings changed")
            with Image.open(io.BytesIO(data)) as result:
                pair = [ref, result.convert(ref.mode)]
            side = rng.choice(("A", "B"))
            if side == "B":
                pair.reverse()
            writer.writerow((index, row["file"], row["candidate"], side))
            page.write(f"<article><h2>{index}</h2>")
            for level in ((0, 255) if ref.mode == "RGBA" else (0,)):
                page.write("<section>")
                for image in pair:
                    page.write(picture(composite(image, level), int(row["left"]), int(row["top"])))
                page.write("</section>")
            page.write("</article>")


def summarize(source: Path, samples: Path, output: Path) -> None:
    rows = read_rows(samples)
    grouped: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        grouped[row["file"]].append(row)
    expected = {(label, str(trial)) for label in CANDIDATES for trial in (1, 2, 3)}
    if len(grouped) != 65 or any(
        len(items) != len(expected) or {(r["candidate"], r["trial"]) for r in items} != expected
        for items in grouped.values()
    ):
        raise ValueError("expected 65 images and three measurements per candidate")
    unique = [r for r in rows if r["trial"] == "1"]
    calibration = [r for r in unique if r["split"] == "calibration" and r["candidate"] == "q85"]
    metrics = ("global_rmse", "local_rmse")
    limits = {m: quantiles([float(r[m]) for r in calibration], method="inclusive")[2] for m in metrics}
    print("Exploratory Q85 upper quartiles", limits)
    output.mkdir(parents=True)
    with (output / "manifest.csv").open("x", newline="", encoding="utf8") as manifest:
        fields = ["file", "split", "sha256", "format", "width", "height", "mode", "icc",
                  "orientation", "input_bytes"]
        manifest_writer = csv.DictWriter(manifest, fieldnames=fields, extrasaction="ignore")
        manifest_writer.writeheader()
        for items in grouped.values():
            manifest_writer.writerow(items[0])
    with (output / "summary.csv").open("x", newline="", encoding="utf8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("split", "candidate", "count", "input_bytes", "output_bytes",
                         "exact", "within_limits", "median_global", "median_local",
                         "median_encode_ms", "max_python_bytes"))
        for split in ("calibration", "validation"):
            for label in CANDIDATES:
                trials = [r for r in rows if r["split"] == split and r["candidate"] == label]
                group = [r for r in trials if r["trial"] == "1"]
                writer.writerow((
                    split, label, len(group), sum(int(r["input_bytes"]) for r in group),
                    sum(int(r["output_bytes"]) for r in group), sum(r["exact"] == "True" for r in group),
                    sum(all(float(r[m]) <= limits[m] for m in metrics) for r in group),
                    *(round(median(float(r[m]) for r in group), 4) for m in metrics),
                    round(median(float(r["encode_ms"]) for r in trials), 4),
                    max(int(r["python_peak_bytes"]) for r in trials),
                ))
            # Include one passing and one failing lossy candidate when available.
            pairs: list[Row] = []
            for items in grouped.values():
                candidates = [r for r in items if r["trial"] == "1" and r["split"] == split
                              and r["candidate"].startswith("q")]
                accepted = [r for r in candidates if all(float(r[m]) <= limits[m] for m in metrics)]
                rejected = [r for r in candidates if r not in accepted]
                if accepted:
                    pairs.append(min(accepted, key=lambda r: int(r["output_bytes"])))
                if rejected:
                    pairs.append(rejected[-1])
            review(source, pairs, output / split)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("samples", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    summarize(args.source, args.samples, args.output)
