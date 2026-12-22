"""Verified candidate search across static image codecs."""

from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from PIL import Image

from .codecs import ERRORS, REGISTRY, eligible, probe
from .codecs.base import CandidateConfig, opaque
from .encoder import EncoderConfig, encode_webp, load_reference, normalized_exif
from .processor import ProcessingOptions, ProcessingResult, _apply_watermark
from .quality import evaluate
from .search import PROFILE, candidates, describe, rank, signature


class SearchFailure(ValueError):
    def __init__(
        self, reason: str, attempts: list[dict], search: dict | None = None
    ) -> None:
        super().__init__(reason)
        self.attempts = tuple(attempts)
        self.search = search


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
    requested = options.requested_format
    names = (
        options.active_codecs
        or eligible(requested, options.mode, options.compatibility)[0]
    )
    if not names:
        raise SearchFailure("codec_unavailable", [])
    search = {
        "skipped_codecs": {},
        "skipped_candidates": [],
        "stop_reason": "exhausted",
    }
    if "jpeg" in names and not opaque(im):
        names = tuple(n for n in names if n != "jpeg")
        search["skipped_codecs"]["jpeg"] = "non_opaque_alpha"
    if not names:
        raise SearchFailure("codec_incompatible", [], search)
    if requested == "webp":
        items = [
            CandidateConfig("webp", "lossless" if p.lossless else "visual", p)
            for p in presets(options.mode, options.effort)
        ]
        budget = len(items)
    else:
        items, budget = candidates(
            names, options.mode, options.effort, requested == "auto"
        )
    search["candidate_budget"] = budget
    adaptive = options.strategy == "adaptive"
    if adaptive:
        features = describe(ref)
        search["features"] = features
        items = rank(items, features)
    best = None
    attempts = []
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as folder:
        winner = Path(folder) / "best"
        for idx, cfg in enumerate(items):
            if (
                requested == "webp"
                and options.mode == "visual"
                and cfg.lossless
                and options.effort != "max"
                and best
            ):
                search["stop_reason"] = "fallback_not_needed"
                break
            if adaptive and best and idx >= max(len(names), len(items) // 2):
                scores = PROFILE["groups"].get(features["group"], PROFILE["priority"])
                remaining = max(scores.get(signature(c), 0) for c in items[idx:])
                if (
                    remaining <= 0
                    or best[0] < ref.input_bytes
                    and remaining <= scores.get(signature(best[1]), 0)
                ):
                    search["stop_reason"] = "low_expected_gain"
                    break
            name = cfg.format_id
            adapter = REGISTRY[name]
            active = Path(folder) / ("candidate" + adapter.extension)
            cap = probe(name, name == "jxl")
            record = dict(
                format_id=name,
                mode=cfg.coding_mode,
                params=asdict(cfg.params),
                backend=cap.backend,
                backend_version=cap.backend_version,
                status="error",
                reason="encode_failed",
                bytes=None,
                ssim=None,
                psnr_db=None,
                psnr_is_infinite=False,
                local_ssim_min=None,
            )
            if isinstance(cfg.params, EncoderConfig):
                record.update(quality=cfg.params.quality, method=cfg.params.method)
            attempts.append(record)
            start = perf_counter()
            try:
                active.unlink(missing_ok=True)
                if isinstance(cfg.params, EncoderConfig):
                    size = encode_webp(ref, cfg.params, active)
                else:
                    size = adapter.encode(ref, cfg, active)
                record.update(bytes=size, reason="decode_failed")
                gate = evaluate(
                    ref, adapter.decode(active), cfg.coding_mode, expected_format=name
                )
                record.update(
                    reason=gate.reason_code,
                    ssim=gate.ssim,
                    psnr_db=gate.psnr_db,
                    psnr_is_infinite=gate.psnr_is_infinite,
                    local_ssim_min=gate.local_ssim_min,
                    status="passed" if gate.passed else "rejected",
                )
                if gate.passed and (best is None or size < best[0]):
                    record.update(reason="write_failed", status="error")
                    active.replace(winner)
                    best = (size, cfg, idx)
                    record.update(reason="ok", status="passed")
            except ERRORS as exc:
                if isinstance(exc, TimeoutError) or str(exc) in (
                    "format_mismatch",
                    "unsupported_output",
                ):
                    record.update(reason=str(exc))
            finally:
                record.update(
                    reason_code=record["reason"],
                    elapsed_ms=1000 * (perf_counter() - start),
                )
                if name == "jxl":
                    record["external"] = list(getattr(adapter, "log", []))
                active.unlink(missing_ok=True)
        search["skipped_candidates"] = [
            dict(
                format_id=c.format_id,
                params=asdict(c.params),
                reason=search["stop_reason"],
            )
            for c in items[len(attempts) :]
        ]
        if best is None:
            reason = (
                "quality_unmet"
                if any(r["status"] == "rejected" for r in attempts)
                else attempts[-1]["reason"]
            )
            raise SearchFailure(reason, attempts, search)
        size, config, index = best
        attempts[index]["selected"] = True
        if size >= ref.input_bytes and options.if_not_smaller == "skip":
            raise SearchFailure("not_smaller", attempts, search)
        adapter = REGISTRY[config.format_id]
        final = (
            destination.with_suffix(adapter.extension)
            if requested == "auto"
            else destination
        )
        if final.resolve() == source.resolve():
            raise SearchFailure("target_conflict", attempts, search)
        start = perf_counter()
        try:
            if (
                winner.stat().st_size != size
                or not evaluate(
                    ref,
                    adapter.decode(winner),
                    config.coding_mode,
                    expected_format=config.format_id,
                ).passed
            ):
                raise ValueError("verification_failed")
        except ERRORS as exc:
            raise SearchFailure("verification_failed", attempts, search) from exc
        search["verification_ms"] = 1000 * (perf_counter() - start)
        try:
            winner.replace(final)
        except OSError as exc:
            raise SearchFailure("write_failed", attempts, search) from exc
    return ProcessingResult(
        source,
        final,
        ref.input_bytes,
        size,
        *im.size,
        tuple(attempts),
        transformed,
        format_id=config.format_id,
        search=search,
    )
