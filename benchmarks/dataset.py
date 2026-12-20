"""Generate a reproducible engineering corpus, not a human validation set."""

import csv, hashlib
from pathlib import Path
import skimage, matplotlib
from PIL import Image
from .fixtures import build, PHOTOS


def main() -> None:
    root = Path(__file__).parent / "dataset"
    photos = Path(skimage.__file__).parent / "data"
    images = root / "images"
    build(photos, images)
    for index, name in enumerate(
        [
            "clock_motion.png",
            "ihc.png",
            "microaneurysms.png",
            "retina.jpg",
            "text.png",
            "page.png",
            "grace_hopper.jpg",
        ],
        13,
    ):
        path = (
            Path(matplotlib.get_data_path()) / "sample_data" if index == 19 else photos
        ) / name
        with Image.open(path) as original:
            im = original.convert("RGB")
            im.thumbnail((384, 256))
            im.info.clear()
            exif = Image.Exif()
            exif[274] = index - 11
            exif[305] = "Slice"
            im.save(
                images / "photo" / f"{index}.webp",
                lossless=True,
                exif=exif,
                xmp=b"<x:xmpmeta xmlns:x='adobe:ns:meta/'/>",
            )
    with (root / "manifest.csv").open("w", newline="", encoding="utf8") as f:
        writer = csv.writer(f)
        writer.writerow(
            "image_id path category tags split sha256 format width height has_alpha has_icc orientation license".split()
        )
        for path in sorted(images.glob("*/*")):
            category = path.parent.name
            i = int(path.stem)
            photo = category == "photo"
            if not photo and i >= 10:
                continue
            with Image.open(path) as im:
                writer.writerow(
                    [
                        category + path.stem,
                        path.relative_to(root).as_posix(),
                        category,
                        ("sample" if photo else "synthetic"),
                        "calibration" if i < (14 if photo else 7) else "validation",
                        hashlib.sha256(path.read_bytes()).hexdigest(),
                        im.format,
                        *im.size,
                        im.mode == "RGBA",
                        bool(im.info.get("icc_profile")),
                        im.getexif().get(274, 1),
                        (
                            (
                                (PHOTOS[i] if i < 13 else path.stem)
                                + " upstream sample - local testing only"
                            )
                            if photo
                            else "Chop fixtures"
                        ),
                    ]
                )


if __name__ == "__main__":
    main()
