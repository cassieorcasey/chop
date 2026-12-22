"""Typed static image codecs and shared Pillow transport."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from PIL import Image

from ..encoder import EncoderConfig as WebPConfig
from ..encoder import ReferenceImage


@dataclass(frozen=True)
class CodecCapabilities:
    format_id: str
    extension: str
    can_lossless: bool
    can_lossy: bool
    supports_alpha: bool
    available: bool
    backend: str
    backend_version: str | None
    encoder: bool
    decoder: bool
    reason: str = ""


@dataclass(frozen=True)
class JpegConfig:
    quality: int = 90
    subsampling: str = "4:4:4"
    optimize: bool = True
    progressive: bool = True


@dataclass(frozen=True)
class PngConfig:
    compress_level: int = 6
    optimize: bool = False


@dataclass(frozen=True)
class AvifConfig:
    quality: int = 90
    speed: int = 6
    subsampling: str = "4:4:4"
    max_threads: int = 1


@dataclass(frozen=True)
class JxlConfig:
    distance: float = 0
    effort: int = 5


Params = WebPConfig | JpegConfig | PngConfig | AvifConfig | JxlConfig
TYPES = {
    "webp": WebPConfig,
    "jpeg": JpegConfig,
    "png": PngConfig,
    "avif": AvifConfig,
    "jxl": JxlConfig,
}


@dataclass(frozen=True)
class CandidateConfig:
    format_id: str
    coding_mode: str
    params: Params

    def __post_init__(self) -> None:
        p = self.params
        if type(p) is not TYPES.get(self.format_id):
            raise ValueError("invalid codec parameters")
        exact = (
            isinstance(p, PngConfig)
            or isinstance(p, WebPConfig)
            and p.lossless
            or isinstance(p, JxlConfig)
            and p.distance == 0
        )
        if self.coding_mode != ("lossless" if exact else "visual"):
            raise ValueError("codec_incompatible")
        if isinstance(p, (PngConfig, JpegConfig)) and type(p.optimize) is not bool:
            raise ValueError("invalid optimize flag")
        if isinstance(p, JpegConfig) and type(p.progressive) is not bool:
            raise ValueError("invalid progressive flag")
        if isinstance(p, (JpegConfig, AvifConfig)) and (
            type(p.quality) is not int
            or not 1 <= p.quality <= 100
            or p.subsampling not in ("4:4:4", "4:2:0")
        ):
            raise ValueError("invalid quality or subsampling")
        if isinstance(p, AvifConfig) and (
            p.max_threads != 1 or type(p.speed) is not int or not 0 <= p.speed <= 10
        ):
            raise ValueError("invalid AVIF settings")
        if isinstance(p, PngConfig) and (
            type(p.compress_level) is not int or not 0 <= p.compress_level <= 9
        ):
            raise ValueError("invalid PNG level")
        if isinstance(p, JxlConfig) and (
            type(p.distance) not in (int, float)
            or not 0 <= p.distance <= 25
            or type(p.effort) is not int
            or not 1 <= p.effort <= 9
        ):
            raise ValueError("invalid JXL settings")

    @property
    def lossless(self) -> bool:
        return self.coding_mode == "lossless"


@dataclass(frozen=True)
class DecodedCandidate:
    raster: Image.Image
    format_id: str
    frames: int = 1

    @property
    def color_mode(self) -> str:
        return self.raster.mode

    @property
    def metadata(self) -> dict[str, bytes]:
        return {
            k: self.raster.info[k]
            for k in ("icc_profile", "exif", "xmp")
            if k in self.raster.info
        }


class Codec(Protocol):
    def probe(self, verify: bool = True) -> CodecCapabilities: ...

    format_id: str
    extension: str

    def encode(
        self, ref: ReferenceImage, config: CandidateConfig, dest: Path
    ) -> int: ...
    def decode(self, path: Path) -> DecodedCandidate: ...


def opaque(im: Image.Image) -> bool:
    return im.mode == "RGB" or im.getchannel("A").getextrema() == (255, 255)


class RegisteredCodec:
    format_id: str
    extension: str

    def probe(self, verify: bool = True) -> CodecCapabilities:
        from . import probe

        return probe(self.format_id, verify)


class PillowCodec(RegisteredCodec):
    format_id: str
    extension: str

    def encode(self, ref: ReferenceImage, config: CandidateConfig, dest: Path) -> int:
        if config.format_id != self.format_id:
            raise ValueError("codec_incompatible")
        image = ref.raster.copy()
        image.info.clear()
        self.save(image, dest, dict(ref.metadata), config)
        return dest.stat().st_size

    def save(
        self, image: Image.Image, dest: Path, meta: dict, config: CandidateConfig
    ) -> None:
        image.save(dest, format=self.format_id.upper(), **meta, **asdict(config.params))

    def decode(self, path: Path) -> DecodedCandidate:
        with Image.open(path) as im:
            if im.format != self.format_id.upper():
                raise ValueError("format_mismatch")
            frames = getattr(im, "n_frames", 1)
            if frames != 1 or im.mode not in ("RGB", "RGBA"):
                raise ValueError("unsupported_output")
            im.load()
            if "XML:com.adobe.xmp" in im.info:
                im.info["xmp"] = im.info["XML:com.adobe.xmp"].encode("utf8")
            return DecodedCandidate(im.copy(), self.format_id, frames)
