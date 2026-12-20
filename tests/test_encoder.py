import pytest
from pathlib import Path
from PIL import Image, ImageCms
from src.encoder import EncoderConfig, load_reference, encode_webp
from src.quality import evaluate


@pytest.mark.parametrize("mode", ["RGBA", "RGB"])
@pytest.mark.parametrize("orientation", range(2, 9))
def test_exact(tmp_path: Path, mode: str, orientation: int) -> None:
    src = tmp_path / "raw.png"
    im = Image.new(mode, (13, 9), (50, 60, 70))
    if mode == "RGBA":
        im.putpixel((0, 0), (50, 60, 70, 0))
        im.putpixel((1, 1), (0, 0, 0, 120))
    exif = Image.Exif()
    exif[274] = orientation
    exif[305] = "test"
    im.save(
        src,
        exif=exif,
        icc_profile=ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes(),
    )
    ref = load_reference(src)
    assert ref.raster.size == ((9, 13) if orientation >= 5 else (13, 9))
    dest = tmp_path / "a.webp"
    encode_webp(ref, EncoderConfig(True, 50, 4), dest)
    assert evaluate(ref, dest, "lossless").passed
    assert not evaluate(load_reference(src, "strip"), dest, "lossless").metadata_valid
    assert "icc_profile" in load_reference(src, "strip").metadata


def test_limits(tmp_path: Path) -> None:
    p = tmp_path / "a.png"
    im = Image.new("RGB", (8, 8))
    im.save(p, icc_profile=b"bad")
    with pytest.raises(ValueError, match="resource_limit"):
        load_reference(p, max_pixels=1)
    with pytest.raises(ValueError, match="unsupported_metadata"):
        load_reference(p)
    im.convert("L").save(p)
    with pytest.raises(ValueError, match="unsupported_input"):
        load_reference(p)
    im.save(p, save_all=True, append_images=[Image.new("RGB", im.size, "red")])
    with pytest.raises(ValueError, match="unsupported_input"):
        load_reference(p)
