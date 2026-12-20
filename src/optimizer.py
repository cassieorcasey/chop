"""Bounded, deterministic WebP candidate search."""

from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
from PIL import Image
from .encoder import EncoderConfig, encode_webp, load_reference, normalized_exif
from .quality import evaluate
from .processor import ProcessingOptions, ProcessingResult, _apply_watermark


class SearchFailure(ValueError):
    def __init__(self, reason: str, attempts: list[dict]) -> None:
        super().__init__(reason)
        self.attempts = tuple(attempts)


def presets(mode: str, effort: str) -> list[EncoderConfig]:
    depth = ("fast", "balanced", "max").index(effort)
    profiles = []
    if mode == "visual":
        profiles = [
            EncoderConfig(False, q, 4)
            for q in ([70, 85] if not depth else [55, 70, 80, 85, 90])
        ]
        if depth == 2:
            profiles.extend(
                EncoderConfig(False, q, 6) for q in (45, 55, 65, 70, 75, 80, 85, 90, 95)
            )
    count = 1 if mode == "visual" and depth < 2 else depth + 1
    return profiles + [
        EncoderConfig(True, q, m) for q, m in [(50, 4), (80, 4), (100, 6)][:count]
    ]


def optimize(
    source: Path, destination: Path, options: ProcessingOptions
) -> ProcessingResult:
    ref = load_reference(source, options.metadata)
    im = ref.raster
    if im.width > options.max_width:
        im = im.resize(
            (options.max_width, max(1, im.height * options.max_width // im.width)),
            Image.Resampling.LANCZOS,
        )
    if options.watermark and options.opacity:
        im = _apply_watermark(im, options.watermark, options.opacity).convert(
            ref.raster.mode
        )
    transformed = im is not ref.raster
    if transformed and "exif" in ref.metadata:
        ref = replace(
            ref, metadata={**ref.metadata, "exif": normalized_exif(ref.raster, im.size)}
        )
    ref = replace(ref, raster=im)
    best = None
    attempts = []
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as folder:
        active = Path(folder) / "candidate.webp"
        winner = Path(folder) / "winner.webp"
        for profile in presets(options.mode, options.effort):
            if (
                options.mode == "visual"
                and profile.lossless
                and options.effort != "max"
                and best
            ):
                break
            mode = "lossless" if profile.lossless else "visual"
            record = {
                "mode": mode,
                "quality": profile.quality,
                "method": profile.method,
                "reason": "encode_failed",
            }
            attempts.append(record)
            try:
                size = encode_webp(ref, profile, active)
                record.update(bytes=size, reason="decode_failed")
                gate = evaluate(ref, active, mode)
                record.update(
                    reason=gate.reason_code,
                    ssim=gate.ssim,
                    psnr_db=gate.psnr_db,
                    local=gate.local_ssim_min,
                )
                if gate.passed and (best is None or size < best[0]):
                    record.update(reason="write_failed")
                    active.replace(winner)
                    best = (size, mode, len(attempts) - 1)
                    record.update(reason="ok")
            except (
                OSError,
                ValueError,
                SyntaxError,
                OverflowError,
                Image.DecompressionBombError,
            ):
                continue
        if best is None:
            raise SearchFailure(
                (
                    "quality_unmet"
                    if any("ssim" in a for a in attempts)
                    else attempts[-1]["reason"]
                ),
                attempts,
            )
        size, mode, index = best
        attempts[index]["selected"] = True
        if size >= ref.input_bytes and options.if_not_smaller == "skip":
            raise SearchFailure("not_smaller", attempts)
        if winner.stat().st_size != size or not evaluate(ref, winner, mode).passed:
            raise SearchFailure("verification_failed", attempts)
        winner.replace(destination)
    return ProcessingResult(
        source,
        destination,
        ref.input_bytes,
        size,
        *im.size,
        tuple(attempts),
        transformed
    )
