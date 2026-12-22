"""Single-image processing and WebP output."""

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image, ImageDraw, ImageFont, ImageOps


@dataclass(frozen=True)
class ProcessingOptions:
    max_width: int = 1920
    quality: int = 82
    watermark: Path | str | None = None
    opacity: float = 0.35
    mode: str = "legacy"
    effort: str = "balanced"
    metadata: str = "preserve"
    if_not_smaller: str = "skip"
    requested_format: str = "webp"
    compatibility: str = "universal"
    strategy: str = "exhaustive"
    active_codecs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (
            self.mode not in ("legacy", "visual", "lossless")
            or self.effort not in ("fast", "balanced", "max")
            or self.metadata not in ("preserve", "strip")
            or self.if_not_smaller not in ("skip", "keep")
        ):
            raise ValueError("invalid optimization policy")
        if (
            self.requested_format not in ("webp", "png", "jpeg", "avif", "jxl", "auto")
            or self.strategy not in ("adaptive", "exhaustive")
            or self.compatibility not in ("universal", "web", "archive")
        ):
            raise ValueError("invalid format policy")
        if (
            self.mode == "legacy"
            and self.requested_format != "webp"
            or self.mode == "lossless"
            and self.requested_format in ("jpeg", "avif")
            or self.strategy == "adaptive"
            and self.requested_format != "auto"
        ):
            raise ValueError("codec_incompatible")
        if self.max_width < 1:
            raise ValueError("max_width must be at least 1")
        if not 1 <= self.quality <= 100:
            raise ValueError("quality must be between 1 and 100")
        if not 0 <= self.opacity <= 1:
            raise ValueError("opacity must be between 0 and 1")
        if isinstance(self.watermark, str) and not self.watermark.strip():
            raise ValueError("watermark text must contain visible characters")


@dataclass(frozen=True)
class ProcessingResult:
    source: Path
    destination: Path
    input_bytes: int
    output_bytes: int
    width: int
    height: int
    attempts: tuple[dict, ...] = ()
    transformed: bool = False
    elapsed_seconds: float = 0.0
    format_id: str = "webp"
    search: dict | None = None


def load_png_watermark(path: Path) -> Image.Image:
    """Load a PNG watermark that contains transparent pixels."""
    with Image.open(path) as image:
        if image.format != "PNG":
            raise ValueError("watermark file must be a PNG")
        logo = image.convert("RGBA")
        if logo.getchannel("A").getextrema()[0] == 255:
            raise ValueError("watermark PNG must contain transparent pixels")
        return logo


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_file = "PlusJakartaSans-SemiBold.ttf"
    candidates = [
        Path(__file__).resolve().parent.parent / "assets" / "fonts" / font_file,
        Path(font_file),
        Path("DejaVuSans.ttf"),
    ]
    if sys.platform == "win32":
        windows = Path(os.environ.get("WINDIR", "C:/Windows"))
        candidates.append(windows / "Fonts" / "arial.ttf")
    elif sys.platform == "darwin":
        candidates.append(Path("/System/Library/Fonts/Supplemental/Arial.ttf"))
    else:
        candidates.append(Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))

    for candidate in candidates:
        try:
            return ImageFont.truetype(str(candidate), size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _render_text(text: str) -> Image.Image:
    font_size = 48
    spacing = 8
    clean_text = text.strip()
    font = _load_font(font_size)
    measure = ImageDraw.Draw(Image.new("L", (1, 1)))
    left, top, right, bottom = measure.multiline_textbbox(
        (0, 0), clean_text, font=font, spacing=spacing
    )
    if right <= left or bottom <= top:
        raise ValueError("watermark text has no drawable area")
    pad_x = round(font_size * 0.55)
    pad_y = round(font_size * 0.36)
    width = right - left + 2 * pad_x
    height = bottom - top + 2 * pad_y
    layer = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle(
        (0, 0, width - 1, height - 1),
        radius=4,
        fill=(15, 23, 42, 72),
        outline=(255, 255, 255, 235),
        width=2,
    )
    draw.multiline_text(
        (pad_x - left, pad_y - top),
        clean_text,
        font=font,
        spacing=spacing,
        fill=(255, 255, 255, 255),
    )
    return layer


def _apply_watermark(
    image: Image.Image, watermark: Path | str, opacity: float
) -> Image.Image:
    canvas = image.convert("RGBA")
    layer = (
        load_png_watermark(watermark)
        if isinstance(watermark, Path)
        else _render_text(watermark)
    )
    width, height = canvas.size
    width_percent = 24 if isinstance(watermark, str) else 15
    margin = min(width * 2 // 100, (width - 1) // 2, (height - 1) // 2)
    layer.thumbnail(
        (max(1, width * width_percent // 100), height - 2 * margin),
        Image.Resampling.LANCZOS,
    )
    layer.putalpha(
        layer.getchannel("A").point([round(i * opacity) for i in range(256)])
    )
    position = (width - margin - layer.width, height - margin - layer.height)
    canvas.alpha_composite(layer, position)
    return canvas


def process_image(
    source: Path, destination: Path, options: ProcessingOptions
) -> ProcessingResult:
    """Normalize, resize, watermark and write one image as WebP."""
    from .codecs import REGISTRY

    if (
        options.requested_format != "auto"
        and destination.suffix.lower() != REGISTRY[options.requested_format].extension
    ):
        raise ValueError("destination must match requested format")
    if source.resolve() == destination.resolve():
        raise ValueError("source and destination must be different files")

    if options.mode != "legacy":
        from .optimizer import optimize

        return optimize(source, destination, options)

    input_bytes = source.stat().st_size
    with Image.open(source) as original:
        image = ImageOps.exif_transpose(original)
        has_alpha = any(band.lower() == "a" for band in image.getbands())
        has_alpha = has_alpha or "transparency" in image.info
        width, height = image.size
        if width > options.max_width:
            # Pillow uses nearest-neighbor for indexed and 1-bit modes.
            if has_alpha or image.mode in {"P", "1"} or image.mode.startswith("I;16"):
                image = image.convert("RGBA" if has_alpha else "RGB")
            new_height = max(1, height * options.max_width // width)
            image = image.resize(
                (options.max_width, new_height), Image.Resampling.LANCZOS
            )

        if options.watermark is not None and options.opacity > 0:
            image = _apply_watermark(image, options.watermark, options.opacity)

        image = image.convert("RGBA" if has_alpha else "RGB")
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: Path | None = None
        try:
            with NamedTemporaryFile(
                mode="w+b", suffix=".tmp", dir=destination.parent, delete=False
            ) as temporary:
                temporary_path = Path(temporary.name)
                image.save(temporary, format="WEBP", quality=options.quality, method=6)
            output_bytes = temporary_path.stat().st_size
            temporary_path.replace(destination)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    return ProcessingResult(source, destination, input_bytes, output_bytes, *image.size)
