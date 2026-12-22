"""Single-worker, journaled static codec measurements."""

import argparse
import csv
import hashlib
import json
import platform
import random
import subprocess
import sys
import threading
from dataclasses import asdict
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from typing import Any

import psutil
from PIL import Image, features
from src.codecs import REGISTRY, probe
from src.codecs.base import CandidateConfig, opaque
from src.encoder import (
    EncoderConfig,
    ReferenceImage,
    decode,
    encode_webp,
    load_reference,
)
from src.quality import QualityResult, QualityThresholds, evaluate

from .matrix import matrix

ROOT = Path(__file__).parent
Row = dict[str, Any]
ERRORS = (
    RuntimeError,
    ValueError,
    OSError,
    SyntaxError,
    OverflowError,
    Image.DecompressionBombError,
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path: Path, data: Any) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf8")
    tmp.replace(path)


def grid(
    cfg: Row, smoke: bool, codec: str = "all"
) -> dict[str, EncoderConfig | CandidateConfig]:
    if cfg["schema_version"] == 2:
        return matrix(cfg, smoke, codec)
    if codec not in ("webp", "all"):
        raise ValueError("use config-multiformat.json")
    profiles = {}
    for family in ("lossy", "lossless"):
        g = cfg[family]
        if g["exact"] is not True or g.get("alpha_quality", 100) != 100:
            raise ValueError("invalid encoder flags")
        for q in g["quality"]:
            for m in g["method"]:
                if type(q) is not int or type(m) is not int:
                    raise ValueError("invalid grid")
                profiles[f"{family}-{q}-{m}"] = EncoderConfig(
                    family == "lossless", q, m
                )
        if not g["quality"] or not g["method"]:
            raise ValueError("empty grid")
    if smoke:
        return {k: profiles[k] for k in [next(iter(profiles)), list(profiles)[-1]]}
    profiles["legacy"] = EncoderConfig(False, 82, 6, 100, False)
    return profiles


def check_codec(folder: Path) -> None:
    if not features.check("webp") or not features.check("littlecms2"):
        raise RuntimeError("missing WebP or ICC")
    im = Image.new("RGBA", (16, 16), (21, 38, 99, 0))
    im.putalpha(Image.frombytes("L", im.size, bytes(range(256))))
    ref = ReferenceImage(folder, 0, im, {}, 1)
    path = folder / "probe.webp"
    for lossless in (True, False):
        encode_webp(ref, EncoderConfig(lossless, 80, 4), path)
        result = evaluate(ref, path, "lossless" if lossless else "visual")
        if not result.alpha_equal or lossless and not result.passed:
            raise RuntimeError("codec integrity failure")


def measure(
    ref: ReferenceImage,
    profile: EncoderConfig | CandidateConfig,
    path: Path,
    limits: QualityThresholds,
) -> Row:
    row = dict(
        **asdict(profile),
        input_bytes=ref.input_bytes,
        width=ref.raster.width,
        height=ref.raster.height,
        output_bytes=None,
        encode_ms=None,
        decode_ms=None,
        evaluation_ms=None,
        **asdict(QualityResult(False, False, False, False, False, "encode_failed")),
    )
    codec = None
    if isinstance(profile, CandidateConfig):
        codec = REGISTRY[profile.format_id]
        path = path.with_suffix(codec.extension)
        row.update(
            params=json.dumps(asdict(profile.params), sort_keys=True),
            lossless=profile.lossless,
            external=None,
        )
        if (
            not probe(profile.format_id).available
            or profile.format_id == "jpeg"
            and not opaque(ref.raster)
        ):
            row.update(
                status="not_applicable",
                reason_code="codec_unavailable"
                if not probe(profile.format_id).available
                else "codec_incompatible",
            )
            return row
    try:
        if codec and codec.format_id == "jxl":
            path.unlink(missing_ok=True)
        start = perf_counter_ns()
        row["output_bytes"] = (
            codec.encode(ref, profile, path)
            if codec
            else encode_webp(ref, profile, path)
        )
        middle = perf_counter_ns()
        row.update(encode_ms=(middle - start) / 1e6, reason_code="decode_failed")
        im = codec.decode(path) if codec else decode(path)
        end = perf_counter_ns()
        row.update(decode_ms=(end - middle) / 1e6, reason_code="evaluation_failed")
        result = evaluate(
            ref,
            im,
            "lossless" if profile.lossless else "visual",
            limits,
            codec.format_id if codec else None,
        )
        row.update(
            asdict(result),
            evaluation_ms=(perf_counter_ns() - end) / 1e6,
            status="passed" if result.passed else "rejected",
        )
    except ERRORS as e:
        row.update(status="error")
        if isinstance(e, OSError) and e.errno:
            row["reason_code"] = "write_failed"
        if isinstance(e, TimeoutError):
            row["reason_code"] = str(e)
    if codec and codec.format_id == "jxl":
        row.update(external=json.dumps(codec.log))
    return row


def monitor(stop: threading.Event, state: Row, interval: int) -> None:
    p = psutil.Process()
    while not stop.is_set():
        try:
            rss = sum(x.memory_info().rss for x in [p, *p.children(recursive=True)])
            state["peak_rss_bytes"] = max(rss, state.get("peak_rss_bytes", 0))
        except psutil.Error:
            stop.wait(interval / 1000)
            continue
        stop.wait(interval / 1000)


def validate(args: argparse.Namespace, cfg: Row, t: Row) -> list[Row]:
    if (
        cfg["schema_version"] not in (1, 2)
        or cfg["workers"] != 1
        or cfg.get("resize") is not None
        or cfg.get("watermark") is not None
        or cfg["metadata_policy"] != "preserve"
        or any(
            type(cfg[k]) is not int or cfg[k] < 1
            for k in ("repetitions", "max_pixels", "sample_ms", "warmups")
        )
    ):
        raise ValueError("invalid measurement config")
    root = args.manifest.resolve().parent
    if args.output.resolve().is_relative_to(root) or args.output.exists():
        raise ValueError("use a fresh output outside dataset")
    with args.manifest.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    ids = set()
    groups = {}
    selected = []
    cats = set()
    for row in rows:
        path = (root / row["path"]).resolve()
        split = row["split"]
        if (
            not path.is_relative_to(root)
            or Path(row["path"]).is_absolute()
            or int(row["width"]) < 1
            or int(row["height"]) < 1
            or not row["category"]
            or not row["format"]
            or not row["image_id"]
            or row["image_id"] in ids
            or split not in ("calibration", "validation")
            or not row["license"]
            or digest(path) != row["sha256"]
        ):
            raise ValueError("invalid manifest or checksum")
        for group in (row["sha256"], row.get("source_id") or row["image_id"]):
            if groups.setdefault(group, split) != split:
                raise ValueError("split leakage")
        ids.add(row["image_id"])
        if split == args.split and (not args.smoke or row["category"] not in cats):
            selected.append(row)
            cats.add(row["category"])
    if not selected:
        raise ValueError("empty split")
    if args.split == "validation" and (
        any(row.get("tags") == "synthetic" for row in rows)
        or not t.get("review_sha256")
    ):
        raise ValueError("validation requires representative reviewed data")
    if args.split == "validation" and (
        t["locked"] is not True or t["calibration_sha256"] != digest(args.manifest)
    ):
        raise ValueError("review and lock thresholds for this manifest first")
    return selected


def execute(
    args: argparse.Namespace,
    cfg: Row,
    t: Row,
    rows: list[Row],
    profiles: dict[str, EncoderConfig | CandidateConfig],
) -> int:
    limits = QualityThresholds(**{k: t[k] for k in asdict(QualityThresholds())})
    if not (
        0 <= limits.min_ssim <= 1
        and 0 <= limits.min_local_ssim <= 1
        and 0 < limits.min_psnr_db < 1000
    ):
        raise ValueError("invalid thresholds")
    out = args.output
    out.mkdir(parents=True)
    rng = random.Random(cfg["seed"])
    reps = 1 if args.smoke else cfg["repetitions"]
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    state = dict(
        schema_version=cfg["schema_version"],
        codec=args.codec,
        backends={n: asdict(probe(n)) for n in cfg.get("codecs", {})},
        run_id=out.name,
        time=datetime.now(timezone.utc).isoformat(),
        commit=commit,
        code_sha256={
            str(p.relative_to(ROOT.parent).as_posix()): digest(p)
            for folder in (ROOT, ROOT.parent / "src", ROOT.parent / "src" / "codecs")
            for p in sorted(folder.glob("*.py"))
        },
        python=sys.version,
        os=platform.platform(),
        cpu=platform.processor(),
        ram=psutil.virtual_memory().total,
        libwebp=features.version("webp"),
        versions={
            x: version(x)
            for x in [
                "Pillow",
                "numpy",
                "scikit-image",
                "psutil",
                "matplotlib",
                "tqdm",
                "pytest",
            ]
        },
        config=cfg,
        thresholds=t,
        manifest_sha256=digest(args.manifest),
        config_sha256=digest(args.config),
        thresholds_sha256=digest(args.thresholds),
        split=args.split,
        smoke=args.smoke,
        expected=len(rows) * len(profiles) * reps,
        attempts=0,
        status="incomplete",
        errors=[],
        source_hashes={r["image_id"]: r["sha256"] for r in rows},
    )
    save(out / "run.json", state)
    stop = threading.Event()
    thread = threading.Thread(
        target=monitor, args=(stop, state, cfg["sample_ms"]), daemon=True
    )
    thread.start()
    start = perf_counter_ns()
    try:
        with (
            TemporaryDirectory(dir=out) as tmp,
            (out / "candidates.csv").open("w", newline="", encoding="utf8") as log,
        ):
            folder = Path(tmp)
            if cfg["schema_version"] == 1:
                check_codec(folder)
            elif not any(probe(p.format_id).available for p in profiles.values()):
                state["errors"].append(["codec_unavailable"])
            target = folder / "candidate.webp"
            writer = None
            warmed = False
            for item in rows:
                path = args.manifest.resolve().parent / item["path"]
                try:
                    ref = load_reference(path, "preserve", cfg["max_pixels"])
                except ERRORS as exc:
                    ref = None
                    reason = (
                        "resource_limit"
                        if isinstance(exc, Image.DecompressionBombError)
                        else (
                            str(exc)
                            if isinstance(exc, ValueError)
                            and str(exc)
                            in (
                                "unsupported_input",
                                "unsupported_metadata",
                                "resource_limit",
                            )
                            else "decode_failed"
                        )
                    )
                if ref is not None and not warmed:
                    for profile in profiles.values():
                        for _ in range(cfg["warmups"]):
                            try:
                                if isinstance(profile, CandidateConfig):
                                    if not probe(profile.format_id).available:
                                        continue
                                    adapter = REGISTRY[profile.format_id]
                                    warm = ref
                                    if profile.format_id == "jpeg" and not opaque(
                                        ref.raster
                                    ):
                                        warm = ReferenceImage(
                                            ref.path,
                                            ref.input_bytes,
                                            ref.raster.convert("RGB"),
                                            ref.metadata,
                                            ref.orientation,
                                        )
                                    warm_path = target.with_suffix(adapter.extension)
                                    warm_path.unlink(missing_ok=True)
                                    adapter.encode(warm, profile, warm_path)
                                else:
                                    encode_webp(ref, profile, target)
                            except ERRORS:
                                state["errors"].append(
                                    [item["image_id"], "warmup", "encode_failed"]
                                )
                    warmed = True
                seen = {}
                for rep in range(1, reps + 1):
                    order = list(profiles)
                    rng.shuffle(order)
                    for key in order:
                        if ref is None:
                            result = dict(
                                **asdict(profiles[key]),
                                input_bytes=path.stat().st_size,
                                width=item["width"],
                                height=item["height"],
                                output_bytes=None,
                                encode_ms=None,
                                decode_ms=None,
                                evaluation_ms=None,
                                **asdict(
                                    QualityResult(
                                        False, False, False, False, False, reason
                                    )
                                ),
                                status="error",
                            )
                        else:
                            result = measure(ref, profiles[key], target, limits)
                        if ref is None and isinstance(profiles[key], CandidateConfig):
                            result.update(
                                external=None,
                                lossless=profiles[key].lossless,
                                params=json.dumps(
                                    asdict(profiles[key].params), sort_keys=True
                                ),
                            )
                        row = dict(
                            run_id=out.name,
                            image_id=item["image_id"],
                            category=item["category"],
                            format=item["format"],
                            split=args.split,
                            candidate_id=key,
                            repetition=rep,
                            color=(
                                "ICC"
                                if ref is not None and "icc_profile" in ref.metadata
                                else "assumed_sRGB"
                            ),
                            **result,
                        )
                        if writer is None:
                            writer = csv.DictWriter(log, fieldnames=list(row))
                            writer.writeheader()
                        writer.writerow(row)
                        state["attempts"] += 1
                        signature = (
                            row["output_bytes"],
                            row["status"],
                            row["reason_code"],
                        )
                        if (
                            seen.setdefault(key, signature) != signature
                            or row["status"] == "error"
                            or (
                                row["reason_code"]
                                not in (
                                    "ok",
                                    "visual_threshold_unmet",
                                    "quality_metric_unavailable",
                                )
                                and key != "legacy"
                                and row["status"] != "not_applicable"
                                and not (
                                    row["reason_code"] == "alpha_mismatch"
                                    and key.startswith(("avif-visual", "jxl-visual"))
                                )
                            )
                        ):
                            state["errors"].append(
                                [item["image_id"], key, rep, row["reason_code"]]
                            )
                    log.flush()
                if digest(path) != item["sha256"]:
                    raise RuntimeError("source changed")
                del ref
        from .summarize import summarize

        summarize(out)
        state["status"] = "failed" if state["errors"] else "completed"
    except Exception:
        state["status"] = "failed"
        raise
    finally:
        stop.set()
        thread.join()
        state["seconds"] = (perf_counter_ns() - start) / 1e9
        state["throughput"] = (
            state["attempts"] / len(profiles) / reps / state["seconds"]
        )
        save(out / "run.json", state)
    return int(state["status"] != "completed")


def main() -> int:
    p = argparse.ArgumentParser()
    for key, default in [
        ("manifest", "dataset/manifest.csv"),
        ("config", "config.json"),
        ("thresholds", "thresholds.json"),
    ]:
        p.add_argument("--" + key, type=Path, default=ROOT / default)
    p.add_argument(
        "--output",
        type=Path,
        default=ROOT / "results" / datetime.now().strftime("%Y%m%d-%H%M%S-%f"),
    )
    p.add_argument(
        "--split", choices=["calibration", "validation"], default="calibration"
    )
    p.add_argument("--codec", choices=["all", *REGISTRY], default="all")
    p.add_argument("--smoke", action="store_true")
    args = p.parse_args()
    try:
        cfg = json.loads(args.config.read_bytes())
        t = json.loads(args.thresholds.read_bytes())
        profiles = grid(cfg, args.smoke, args.codec)
        rows = validate(args, cfg, t)
        return execute(args, cfg, t, rows, profiles)
    except (KeyError, TypeError, ValueError, FileNotFoundError) as e:
        p.error(str(e))
    except (OSError, RuntimeError) as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
