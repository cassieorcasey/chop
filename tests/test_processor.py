from pathlib import Path

import pytest
from PIL import Image, UnidentifiedImageError

from src.processor import ProcessingOptions, process_image


def test_exif_orientation_is_applied_before_resize(tmp_path: Path) -> None:
    source = tmp_path / "portrait.jpg"
    destination = tmp_path / "portrait.webp"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (160, 80), "navy").save(source, exif=exif)

    result = process_image(source, destination, ProcessingOptions(max_width=100))

    assert (result.width, result.height) == (80, 160)
    with Image.open(destination) as image:
        assert image.format == "WEBP"
        assert image.size == (80, 160)
        assert image.getexif().get(274, 1) == 1


def test_transparent_png_keeps_alpha_after_resize(tmp_path: Path) -> None:
    source = tmp_path / "transparent.png"
    destination = tmp_path / "transparent.webp"
    with Image.new("P", (64, 32), 0) as image:
        image.paste(1, (32, 0, 64, 32))
        image.save(source, transparency=0)

    process_image(source, destination, ProcessingOptions(max_width=32, watermark="X"))

    with Image.open(destination) as image:
        assert image.size == (32, 16)
        assert image.mode == "RGBA"
        alpha = image.getchannel("A")
        assert alpha.getpixel((0, 0)) == 0
        assert alpha.getpixel((31, 0)) == 255


def test_small_image_is_not_upscaled(tmp_path: Path) -> None:
    source = tmp_path / "small.png"
    destination = tmp_path / "small.webp"
    Image.new("RGB", (17, 11), "green").save(source)

    result = process_image(source, destination, ProcessingOptions(max_width=1920))

    with Image.open(destination) as image:
        assert image.size == (17, 11)
    assert result.input_bytes == source.stat().st_size
    assert result.output_bytes == destination.stat().st_size


def test_corrupt_file_raises_without_replacing_existing_result(tmp_path: Path) -> None:
    source = tmp_path / "corrupt.jpg"
    destination = tmp_path / "corrupt.webp"
    source.write_bytes(b"")
    previous = b"previous result"
    destination.write_bytes(previous)

    with pytest.raises(UnidentifiedImageError):
        process_image(source, destination, ProcessingOptions())

    assert destination.read_bytes() == previous
    assert list(tmp_path.glob("*.tmp")) == []
