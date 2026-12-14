"""Build a local benchmark corpus from sample photos and deterministic test patterns."""

import argparse
from pathlib import Path
from random import Random

from PIL import Image, ImageCms, ImageDraw, ImageFont, ImageOps

PHOTOS = (
    "astronaut.png", "brick.png", "camera.png", "chelsea.png", "coffee.png",
    "coins.png", "grass.png", "gravel.png", "hubble_deep_field.jpg", "moon.png",
    "motorcycle_left.png", "rocket.jpg", "cell.png",
)
GROUPS = ("photo", "illustration", "screen", "gradient", "alpha")


def pattern(group: str, index: int) -> Image.Image:
    """Generate distinct text layouts, gradients, or vector-like scenes."""
    rng = Random(f"{group}-{index}")
    color = tuple(rng.randrange(20, 235) for _ in range(3))
    size = (320, 192)
    if group == "gradient":
        ramp = Image.radial_gradient("L") if index % 2 else Image.linear_gradient("L")
        ramp = ramp.rotate(index * 13, expand=True).resize(size)
        return ImageOps.colorize(ramp, color, (240, 247, 255))
    if group == "screen":
        image = Image.new("RGB", size, "#fafafa" if index % 2 else "#162031")
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 320, 26), fill=color)
        font = ImageFont.load_default(size=10 + index)
        draw.text((7, 2), f"Batch {index + 1} / files", font=font, fill="white")
        for row in range(6):
            draw.text((7, 30 + row * 26), f"IMG_{rng.randrange(10000):04}.png   {rng.randrange(999)} KB",
                      fill="#102340" if index % 2 else "#f0f5fa", font=font)
        return image
    transparent = group == "alpha"
    image = Image.new("RGBA", size, (*color, 0)) if transparent else Image.new("RGB", size, color)
    draw = ImageDraw.Draw(image)
    for _ in range(8 + index):
        x, y = rng.randrange(300), rng.randrange(170)
        rgb = tuple(rng.randrange(256) for _ in range(3))
        fill = (*rgb, rng.randrange(10, 256)) if transparent else rgb
        shape = draw.ellipse if rng.random() < 0.5 else draw.rectangle
        shape((x, y, x + rng.randrange(10, 120), y + rng.randrange(10, 100)), fill=fill)
    return image


def build(photos: Path, output: Path) -> None:
    """Create 13 files per category in a fresh directory."""
    output.mkdir(parents=True)
    profile = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    # Normalize the ICC creation date so reruns on the same build have stable hashes.
    profile[24:36] = bytes.fromhex("07ea 0001 0001 0000 0000 0000")
    for group in GROUPS:
        folder = output / group
        folder.mkdir()
        for index, name in enumerate(PHOTOS):
            if group == "photo":
                with Image.open(photos / name) as original:
                    image = original.convert("RGB")
                    image.thumbnail((384, 256), Image.Resampling.LANCZOS)
                    image.info.clear()
            else:
                image = pattern(group, index)
            suffix = ".jpg" if group == "photo" and index % 2 == 0 else ".png"
            metadata: dict[str, bytes] = {}
            if index in (1, 10):
                metadata["icc_profile"] = bytes(profile)
            if index in (2, 11):
                exif = Image.Exif()
                exif[274] = 6
                metadata["exif"] = exif.tobytes()
            image.save(folder / f"{index:02}{suffix}", quality=75, **metadata)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("photos", type=Path, help="scikit-image sample data directory")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.photos, args.output)
