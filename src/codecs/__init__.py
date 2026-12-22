"""Codec discovery. Planning never writes probe files."""

import re
from dataclasses import replace
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, __version__, features

from ..encoder import ReferenceImage
from .avif import AVIF
from .base import (
    AvifConfig,
    CandidateConfig,
    Codec,
    CodecCapabilities,
    JpegConfig,
    JxlConfig,
    PngConfig,
    WebPConfig,
)
from .jpeg import JPEG
from .jxl import JXL, binary, invoke
from .png import PNG
from .webp import WebP

REGISTRY: dict[str, Codec] = {
    c.format_id: c for c in (JPEG(), PNG(), WebP(), AVIF(), JXL())
}
PROFILES = {
    "universal": ("jpeg", "png", "webp"),
    "web": ("jpeg", "png", "webp", "avif"),
    "archive": tuple(REGISTRY),
}
SAMPLES = {
    "jpeg": JpegConfig(),
    "png": PngConfig(),
    "webp": WebPConfig(True, 50, 4),
    "avif": AvifConfig(100),
    "jxl": JxlConfig(),
}
ERRORS = (
    OSError,
    ValueError,
    RuntimeError,
    OverflowError,
    SyntaxError,
    Image.DecompressionBombError,
)


def normalize(value: str) -> str:
    return "jpeg" if value == "jpg" else value


@cache
def probe(name: str, verify: bool = True) -> CodecCapabilities:
    codec = REGISTRY[name]
    lossless = name in ("png", "webp", "jxl")
    backend = "Pillow " + __version__
    hint = "install Pillow with " + name.upper() + " support"
    if name == "jxl":
        enc, dec = bool(binary("cjxl")), bool(binary("djxl"))
        version = None
        backend = "libjxl (experimental)"
        hint = "install matching cjxl and djxl on PATH or set CHOP_CJXL and CHOP_DJXL"
    else:
        Image.init()
        enc, dec = name.upper() in Image.SAVE, name.upper() in Image.OPEN
        feature = {"jpeg": "jpg", "png": "zlib"}.get(name, name)
        version = (
            features.version(feature) if feature in features.get_supported() else None
        )
        if name == "avif":
            hint = "install a Pillow wheel with AV1 encoder and decoder support"
            try:
                from PIL import _avif

                backend += " libavif " + _avif.codec_versions()
                enc = any(
                    _avif.encoder_codec_available(c) for c in ("aom", "rav1e", "svt")
                )
                dec = any(
                    _avif.decoder_codec_available(c)
                    for c in ("dav1d", "aom", "libgav1")
                )
            except (ImportError, AttributeError):
                enc = dec = False
        if name == "webp" and not features.check("webp"):
            enc = dec = False
    cap = CodecCapabilities(
        name,
        codec.extension,
        lossless,
        name != "png",
        name != "jpeg",
        enc and dec,
        backend,
        version,
        enc,
        dec,
        "" if enc and dec else hint,
    )
    if not verify or not cap.available:
        return cap
    try:
        if name == "jxl":
            versions = [
                invoke(tool, ["--version"], []).splitlines()[0]
                for tool in ("cjxl", "djxl")
            ]
            tags = [re.search(r"\d+\.\d+\.\d+", v) for v in versions]
            if not all(tags) or tags[0].group() != tags[1].group():
                raise ValueError("libjxl version mismatch")
            cap = replace(cap, backend_version=" / ".join(versions))
        cfg = CandidateConfig(name, "lossless" if lossless else "visual", SAMPLES[name])
        with TemporaryDirectory() as folder:
            path = Path(folder) / ("probe" + codec.extension)
            for mode in ("RGB", "RGBA") if cap.supports_alpha else ("RGB",):
                im = Image.new(mode, (16, 16), (37, 82, 159))
                if mode == "RGBA":
                    im.putalpha(Image.frombytes("L", im.size, bytes(range(256))))
                codec.encode(ReferenceImage(path, 0, im, {}, 1), cfg, path)
                decoded = codec.decode(path)
                out = decoded.raster
                if (
                    out.size != im.size
                    or out.mode != mode
                    or (lossless and out.tobytes() != im.tobytes())
                    or (
                        mode == "RGBA"
                        and im.getchannel("A").tobytes()
                        != out.getchannel("A").tobytes()
                    )
                ):
                    raise ValueError("probe integrity failure")
                path.unlink()
    except ERRORS + (IndexError,) as exc:
        return replace(
            cap,
            available=False,
            reason=f"{type(exc).__name__} during round trip. {hint}",
        )
    return cap


def eligible(
    requested: str, mode: str, compatibility: str, verify: bool = True
) -> tuple[tuple[str, ...], dict[str, str]]:
    names = PROFILES[compatibility] if requested == "auto" else (normalize(requested),)
    active = []
    excluded = {}
    for name in names:
        cap = probe(name, verify)
        if mode == "lossless" and not cap.can_lossless:
            excluded[name] = "codec_incompatible"
        elif not cap.available:
            excluded[name] = cap.reason
        elif name == "jxl" and requested == "auto":
            excluded[name] = "archive compatibility pending"
        else:
            active.append(name)
    return tuple(active), excluded
