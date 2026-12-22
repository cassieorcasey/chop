"""Static reference loading and Slice 1.0 WebP compatibility."""

from dataclasses import asdict, dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageCms, ImageOps


@dataclass(frozen=True)
class EncoderConfig:
    lossless: bool
    quality: int
    method: int
    alpha_quality: int = 100
    exact: bool = True

    def __post_init__(self) -> None:
        if not (
            type(self.lossless) is bool
            and type(self.exact) is bool
            and type(self.method) is int
            and type(self.quality) is int
            and 0 <= self.quality <= 100
            and 0 <= self.method <= 6
            and self.alpha_quality == 100
            and (self.exact or not self.lossless)
        ):
            raise ValueError("invalid WebP profile")


@dataclass(frozen=True)
class ReferenceImage:
    path: Path
    input_bytes: int
    raster: Image.Image
    metadata: dict[str, bytes]
    orientation: int


def srgb(image: Image.Image) -> Image.Image:
    rgb = image.convert("RGB")
    if profile := image.info.get("icc_profile"):
        try:
            return ImageCms.profileToProfile(
                rgb, BytesIO(profile), ImageCms.createProfile("sRGB"), outputMode="RGB"
            )
        except (ImageCms.PyCMSError, OSError, ValueError) as exc:
            raise ValueError("unsupported_metadata") from exc
    return rgb


def normalized_exif(image: Image.Image, size: tuple[int, int]) -> bytes:
    exif = image.getexif()
    width, height = size
    for tag, value in ((256, width), (257, height), (40962, width), (40963, height)):
        if tag in exif:
            exif[tag] = value
    if 34665 in exif:
        nested = exif.get_ifd(34665)
        for tag, value in ((40962, width), (40963, height)):
            if tag in nested:
                nested[tag] = value
    return exif.tobytes()


def load_reference(
    path: Path, metadata_policy: str = "preserve", max_pixels: int = 12000000
) -> ReferenceImage:
    if metadata_policy not in ("strip", "preserve"):
        raise ValueError("unsupported_metadata")
    with Image.open(path) as im:
        if im.width * im.height > max_pixels or max(im.size) > 16383:
            raise ValueError("resource_limit")
        if (
            im.format not in ("JPEG", "PNG", "BMP", "WEBP")
            or im.mode not in ("RGB", "RGBA")
            or getattr(im, "n_frames", 1) != 1
        ):
            raise ValueError("unsupported_input")
        if im.format == "PNG":
            with path.open("rb") as stream:
                if stream.read(25)[24:25] != bytes([8]):
                    raise ValueError("unsupported_input")
        orientation = im.getexif().get(274, 1)
        if orientation not in range(1, 9):
            raise ValueError("unsupported_metadata")
        raster = ImageOps.exif_transpose(im)
        if "transparency" in raster.info:
            raster = raster.convert("RGBA")
        if raster.info.get("icc_profile"):
            srgb(raster)
        meta = {}
        if raster.info.get("icc_profile"):
            meta["icc_profile"] = raster.info["icc_profile"]
        if metadata_policy == "preserve":
            exif = raster.getexif()
            if exif:
                meta["exif"] = normalized_exif(raster, raster.size)
            xmp = raster.info.get("xmp") or raster.info.get("XML:com.adobe.xmp")
            if xmp:
                meta["xmp"] = xmp.encode() if isinstance(xmp, str) else xmp
    return ReferenceImage(path, path.stat().st_size, raster, meta, orientation)


def encode_webp(
    reference: ReferenceImage, config: EncoderConfig, destination: Path
) -> int:
    reference.raster.save(destination, "WEBP", **asdict(config), **reference.metadata)
    return destination.stat().st_size


def decode(path: Path) -> Image.Image:
    with Image.open(path) as im:
        if im.format != "WEBP" or im.n_frames != 1:
            raise ValueError("decode_failed")
        im.load()
        return im.copy()
