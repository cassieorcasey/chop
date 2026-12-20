from pathlib import Path
import json
from dataclasses import asdict
import pytest
from PIL import Image, ImageDraw
from src.encoder import ReferenceImage
from src.quality import evaluate


@pytest.mark.parametrize("n", [1, 2, 3, 4, 7, 65])
def test_size(n: int) -> None:
    im = Image.new("RGBA", (501, n))
    ref = ReferenceImage(Path(), 1, im, {}, 1)
    result = evaluate(ref, im, "visual")
    assert result.passed == result.psnr_is_infinite == (n >= 3)
    json.dumps(asdict(result), allow_nan=False)
    assert evaluate(ref, im, "lossless").passed
    b = im.copy()
    b.putpixel((0, 0), (1, 2, 3, 0))
    assert evaluate(ref, b, "lossless").reason_code == "pixel_mismatch"
    b.putpixel((0, 0), (1, 2, 3, 10))
    assert evaluate(ref, b, "visual").reason_code == "alpha_mismatch"


def test_local() -> None:
    im = Image.linear_gradient("L").resize((512, 512)).convert("RGB")
    ref = ReferenceImage(Path(), 1, im, {}, 1)
    b = im.copy()
    ImageDraw.Draw(b).text((470, 490), "small", fill="black")
    result = evaluate(ref, b, "visual")
    assert result.ssim > 0.98 and result.local_ssim_min < 0.95 and not result.passed
    assert not evaluate(ref, Image.new("RGB", im.size), "visual").passed
