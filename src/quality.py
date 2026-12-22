"""Quality gates over raw samples and color-managed composites."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image
from skimage.metrics import peak_signal_noise_ratio, structural_similarity

from .codecs.base import DecodedCandidate
from .encoder import ReferenceImage, decode, srgb


@dataclass(frozen=True)
class QualityThresholds:
    min_ssim: float = 0.98
    min_psnr_db: float = 40
    min_local_ssim: float = 0.95
    version: str = "experimental-1"


@dataclass(frozen=True)
class QualityResult:
    dimensions_equal: bool
    pixels_equal: bool
    alpha_equal: bool
    metadata_valid: bool
    passed: bool
    reason_code: str
    ssim: float | None = None
    psnr_db: float | None = None
    psnr_is_infinite: bool = False
    local_ssim_min: float | None = None
    local_ssim_p5: float | None = None
    worst_tile: tuple[int, int, int] | None = None


def offsets(n: int) -> list[int]:
    end = max(0, n - 64)
    return [*range(0, end, 32), end]


def composite(im: Image.Image, bg: int) -> np.ndarray:
    rgb = srgb(im)
    if im.mode == "RGBA":
        rgb = Image.composite(
            rgb, Image.new("RGB", im.size, (bg,) * 3), im.getchannel("A")
        )
    return np.asarray(rgb)


DEFAULT_THRESHOLDS = QualityThresholds()


def evaluate(
    ref: ReferenceImage,
    candidate: Path | Image.Image | DecodedCandidate,
    mode: str,
    thresholds: QualityThresholds = DEFAULT_THRESHOLDS,
    expected_format: str | None = None,
) -> QualityResult:
    if isinstance(candidate, DecodedCandidate):
        if candidate.frames != 1 or (
            expected_format and candidate.format_id != expected_format
        ):
            return QualityResult(False, False, False, False, False, "format_mismatch")
        candidate = candidate.raster
    a = ref.raster
    b = decode(candidate) if isinstance(candidate, Path) else candidate
    dims = a.size == b.size
    x, y = (np.asarray(im.convert("RGBA")) for im in (a, b))
    alpha = dims and np.array_equal(x[:, :, 3], y[:, :, 3])
    pixels = dims and np.array_equal(x, y)
    # WebP stores TIFF bytes without the optional JPEG APP1 prefix.
    metadata = b.getexif().get(274, 1) == 1 and all(
        (b.info.get(k) or b"") == ref.metadata.get(k, b"")
        for k in ("icc_profile", "xmp")
    )
    metadata = metadata and (b.info.get("exif") or b"").removeprefix(
        b"Exif\x00\x00"
    ) == ref.metadata.get("exif", b"").removeprefix(b"Exif\x00\x00")
    flags = (dims, pixels, alpha, metadata)
    for ok, reason in [
        (dims, "dimension_mismatch"),
        (alpha, "alpha_mismatch"),
        (metadata, "metadata_mismatch"),
    ]:
        if not ok:
            return QualityResult(*flags, False, reason)
    if mode == "lossless":
        return QualityResult(*flags, pixels, "ok" if pixels else "pixel_mismatch")
    if mode != "visual":
        raise ValueError("invalid mode")
    if min(a.size) < 3:
        return QualityResult(*flags, False, "quality_metric_unavailable")
    win = min(7, (min(a.size) - 1) // 2 * 2 + 1)
    scores = []
    noise = []
    tiles = []
    for bg in [0, 255] if a.mode == "RGBA" else [0]:
        u, v = composite(a, bg), composite(b, bg)
        if np.array_equal(u, v):
            scores.append(1.0)
            noise.append(float("inf"))
            field = np.ones(u.shape[:2])
        else:
            score, full = structural_similarity(
                u, v, channel_axis=-1, data_range=255, win_size=win, full=True
            )
            scores.append(float(score))
            noise.append(float(peak_signal_noise_ratio(u, v, data_range=255)))
            field = full.mean(axis=2)
        # SSIM excludes a window radius at each tile boundary.
        r = win // 2
        for j in offsets(a.height):
            for i in offsets(a.width):
                tile = field[j : j + 64, i : i + 64]
                tiles.append((float(tile[r:-r, r:-r].mean()), (i, j, bg)))
    s, p = min(scores), min(noise)
    local, pos = min(tiles)
    passed = (
        s >= thresholds.min_ssim
        and p >= thresholds.min_psnr_db
        and local >= thresholds.min_local_ssim
    )
    inf = bool(np.isinf(p))
    return QualityResult(
        *flags,
        passed,
        "ok" if passed else "visual_threshold_unmet",
        s,
        None if inf else p,
        inf,
        local,
        float(np.percentile([t[0] for t in tiles], 5)),
        pos,
    )
