"""Prepare anonymous comparisons or lock manually reviewed thresholds."""

import argparse
import ast
import csv
import json
import random
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from src.codecs import REGISTRY
from src.codecs.base import CandidateConfig
from src.encoder import decode, encode_webp, load_reference, srgb

from .run import ROOT, Row, digest, grid, save


def read(path: Path) -> list[Row]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def display(im: Image.Image) -> Image.Image:
    rgb = srgb(im)
    if im.mode == "RGBA":
        return Image.composite(
            rgb, Image.new("RGB", im.size, "#aaaaaa"), im.getchannel("A")
        )
    return rgb


def sheet(a: Image.Image, b: Image.Image, x: int, y: int) -> Image.Image:
    w, h = a.size
    scale = min(1, 720 / max(w, h))
    w, h = max(1, int(w * scale)), max(1, int(h * scale))
    crop = (x, y, min(x + 256, a.width), min(y + 256, a.height))
    col = max(w, crop[2] - x)
    result = Image.new("RGB", (2 * col + 8, h + 8 + crop[3] - y), "#333333")
    for offset, im in [(0, a), (col + 8, b)]:
        result.paste(im.resize((w, h), Image.Resampling.LANCZOS), (offset, 0))
        result.paste(im.crop(crop), (offset, h + 8))
    return result


def prepare(run: Path, manifest: Path, lock: Path | None) -> None:
    state = json.loads((run / "run.json").read_bytes())
    if state["status"] != "completed" or state["manifest_sha256"] != digest(manifest):
        raise ValueError("run/manifest mismatch")
    samples = {r["image_id"]: r for r in read(manifest)}
    profiles = grid(state["config"], state["smoke"], state.get("codec", "all"))
    records = {
        (r["image_id"], r["candidate_id"]): r for r in read(run / "candidates.csv")
    }
    review = read(run / "review.csv")
    folder = run / "blind"
    if lock:
        if state["smoke"] or state["split"] != "calibration" or lock.exists():
            raise ValueError("need completed calibration and fresh output")
        labels = read(folder / "labels.csv")
        if (
            not review
            or {r["blind_id"] for r in review} != {r["blind_id"] for r in labels}
            or len(review) != len(labels)
        ):
            raise ValueError("incomplete review")
        lookup = {r["blind_id"]: r for r in labels}
        for r in review:
            label = lookup[r["blind_id"]]
            if not label["reviewer"] or label["status"] not in (
                "acceptable",
                "uncertain",
                "visible_artifact",
            ):
                raise ValueError("missing label")
            if (
                records[r["image_id"], r["candidate_id"]]["passed"] == "True"
                and label["status"] != "acceptable"
            ):
                raise ValueError("revise thresholds and repeat calibration")
            r.update(label)
        if any(s["tags"] == "synthetic" for s in samples.values()):
            raise ValueError("technical corpus cannot validate visual quality")
        with (run / "review.csv").open("w", encoding="utf8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(review[0]))
            writer.writeheader()
            writer.writerows(review)
        save(
            lock,
            {
                **state["thresholds"],
                "locked": True,
                "calibration_sha256": digest(manifest),
                "review_sha256": digest(folder / "labels.csv"),
            },
        )
        return
    folder.mkdir()
    rng = random.Random(state["config"]["seed"])
    with (
        TemporaryDirectory(dir=run) as tmp,
        (folder / "labels.csv").open("w", encoding="utf8", newline="") as f,
    ):
        writer = csv.writer(f)
        writer.writerow(["blind_id", "reviewer", "location", "artifact", "status"])
        for row in review:
            i, k, blind = row["image_id"], row["candidate_id"], row["blind_id"]
            src = manifest.parent / samples[i]["path"]
            if digest(src) != samples[i]["sha256"]:
                raise ValueError("source changed")
            ref = load_reference(src)
            dest = Path(tmp) / "review.webp"
            record = records[i, k]
            profile = profiles[k]
            adapter = (
                REGISTRY[profile.format_id]
                if isinstance(profile, CandidateConfig)
                else None
            )
            if adapter:
                dest = dest.with_suffix(adapter.extension)
            dest.unlink(missing_ok=True)
            size = (
                adapter.encode(ref, profile, dest)
                if adapter
                else encode_webp(ref, profile, dest)
            )
            if size != int(record["output_bytes"]):
                raise ValueError("unstable encoding")
            x, y, _ = ast.literal_eval(record["worst_tile"] or "(0,0,0)")
            pair = [
                display(ref.raster),
                display(adapter.decode(dest).raster if adapter else decode(dest)),
            ]
            rng.shuffle(pair)
            sheet(*pair, max(0, x - 96), max(0, y - 96)).save(folder / (blind + ".png"))
            writer.writerow([blind, "", "", "", ""])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=ROOT / "dataset/manifest.csv")
    parser.add_argument("--lock", type=Path)
    args = parser.parse_args()
    prepare(args.run, args.manifest, args.lock)
