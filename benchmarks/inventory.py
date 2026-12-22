"""Extend a Slice 1.0 manifest with audited technical metadata."""

import argparse
import csv
from pathlib import Path

from PIL import Image

from .run import ROOT, digest


def inventory(manifest: Path, output: Path) -> None:
    if manifest.resolve().parent != output.resolve().parent:
        raise ValueError("keep relative image paths beside original manifest")
    with manifest.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError("empty manifest")
    splits = {}
    for row in rows:
        path = (manifest.parent / row["path"]).resolve()
        if (
            not path.is_relative_to(manifest.resolve().parent)
            or digest(path) != row["sha256"]
        ):
            raise ValueError("source changed")
        source = row.get("source_id") or row["image_id"]
        if splits.setdefault(source, row["split"]) != row["split"]:
            raise ValueError("split leakage")
        with Image.open(path) as im:
            im.load()
            if (
                im.size != (int(row["width"]), int(row["height"]))
                or im.format != row["format"]
            ):
                raise ValueError("source dimensions or format changed")
            row.update(
                source_id=source,
                has_exif=bool(im.getexif()),
                has_xmp=bool(im.info.get("xmp") or im.info.get("XML:com.adobe.xmp")),
            )
    with output.open("x", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--manifest", type=Path, default=ROOT / "dataset/manifest.csv")
    p.add_argument(
        "--output", type=Path, default=ROOT / "dataset/manifest-multiformat.csv"
    )
    args = p.parse_args()
    inventory(args.manifest, args.output)
