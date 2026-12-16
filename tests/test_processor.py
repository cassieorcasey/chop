from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont, UnidentifiedImageError

from src.processor import ProcessingOptions, _apply_watermark, _load_font, _render_text, process_image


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


def test_watermark_uses_bundled_semibold(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    font = _load_font(48)
    assert isinstance(font, ImageFont.FreeTypeFont)
    expected = Path(__file__).resolve().parents[1] / "assets/fonts/PlusJakartaSans-SemiBold.ttf"
    assert Path(font.path) == expected
    assert font.getname() == ("Plus Jakarta Sans", "SemiBold")


def test_editorial_seal_geometry_and_colors() -> None:
    text = "Cassandra\nStudio"
    measure = ImageDraw.Draw(Image.new("L", (1, 1)))
    left, top, right, bottom = measure.multiline_textbbox((0, 0), text, font=_load_font(48), spacing=8)
    layer = _render_text("  " + text + "  ")
    assert layer.size == (right - left + 52, bottom - top + 34)
    assert layer.getpixel((0, 0)) == (0, 0, 0, 0)
    assert layer.getpixel((layer.width // 2, 0)) == (255, 255, 255, 235)
    assert layer.getpixel((10, 10)) == (15, 23, 42, 72)
    assert layer.getchannel("A").getextrema() == (0, 255)
    assert layer.tobytes() == _render_text(text).tobytes()


def test_seal_contrast_and_opacity() -> None:
    image = Image.new("RGB", (2000, 300), "white")
    layer = _render_text("Chop")
    result = _apply_watermark(image, "Chop", 0.5)
    origin = (2000 - 40 - layer.width, 300 - 40 - layer.height)
    assert result.getpixel((origin[0] + 10, origin[1] + 10)) == (221, 222, 225, 255)
    assert result.getpixel((0, 0)) == (255, 255, 255, 255)


def test_text_seal_and_png_logo_use_separate_width_limits(tmp_path: Path) -> None:
    image = Image.new("RGBA", (500, 300))
    logo = Image.new("RGBA", (500, 100), "white")
    logo.putpixel((0, 0), (0, 0, 0, 0))
    path = tmp_path / "logo.png"
    logo.save(path)

    for watermark, width in (("Cassandra Studio", 120), (path, 75)):
        bounds = _apply_watermark(image, watermark, 1.0).getchannel("A").getbbox()
        assert bounds is not None
        assert bounds[2] - bounds[0] == width
        assert bounds[2:] == (490, 290)
