"""Measure paired end-to-end production runs on a hashed calibration corpus."""

import argparse
import csv
import platform
import shutil
import sys
import threading
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
from src.batch import run_batch
from src.codecs import REGISTRY, probe
from src.processor import ProcessingOptions
from src.search import PROFILE

from .run import ROOT, Row, digest, monitor, save

STRATEGIES = ("webp", "exhaustive", "adaptive")


def measure(source: Path, target: Path, mode: str, strategy: str, workers: int) -> Row:
    options = ProcessingOptions(
        mode=mode,
        effort="balanced",
        requested_format="webp" if strategy == "webp" else "auto",
        compatibility="web" if strategy != "webp" else "universal",
        strategy="adaptive" if strategy == "adaptive" else "exhaustive",
        max_width=16383,
        if_not_smaller="keep",
    )
    row: Row = dict(mode=mode, strategy=strategy, peak_rss_bytes=0)
    stop = threading.Event()
    thread = threading.Thread(target=monitor, args=(stop, row, 50), daemon=True)
    thread.start()
    try:
        start = perf_counter()
        report = run_batch(source, target, options, workers)
        elapsed = perf_counter() - start
    finally:
        stop.set()
        thread.join()
    files = {}
    for result in report.successes:
        if result.destination.stat().st_size != result.output_bytes:
            raise RuntimeError("published size mismatch")
        files[result.source.name] = dict(
            bytes=result.output_bytes,
            format=result.format_id,
            seconds=result.elapsed_seconds,
            count=len(result.attempts),
            sha256=digest(result.destination),
        )
    row.update(
        seconds=elapsed,
        throughput=len(files) / elapsed,
        files=files,
        failures=[x.source.name for x in report.failures],
    )
    return row


def aggregate(runs: list[Row], total: int) -> Row:
    summary = {}
    for mode in ("lossless", "visual"):
        valid = {}
        values = {}
        for strategy in STRATEGIES:
            rows = [r for r in runs if r["mode"] == mode and r["strategy"] == strategy]
            if not rows:
                continue
            keys = set.intersection(*(set(r["files"]) for r in rows))
            stable = {
                k for k in keys if len({r["files"][k]["sha256"] for r in rows}) == 1
            }
            valid[strategy] = {k: rows[0]["files"][k]["bytes"] for k in stable}
            items = [r["files"][k] for r in rows for k in stable]
            times = [f["seconds"] for f in items]
            values[strategy] = dict(
                n=total,
                success=len(stable),
                coverage=len(stable) / total,
                unstable=sorted(keys - stable),
                seconds=median(r["seconds"] for r in rows),
                p95_seconds=float(np.percentile(times, 95)) if times else None,
                peak_rss_bytes=max(r["peak_rss_bytes"] for r in rows),
                throughput=median(r["throughput"] for r in rows),
                mean_attempts=sum(f["count"] for f in items) / len(items)
                if items
                else None,
                winners=dict(Counter(rows[0]["files"][k]["format"] for k in stable)),
            )
        for current, base in [("exhaustive", "webp"), ("adaptive", "exhaustive")]:
            if current not in values or base not in values:
                continue
            common = valid[current].keys() & valid[base].keys()
            baseline = sum(valid[base][k] for k in common)
            a, b = values[current], values[base]
            a.update(
                baseline=base,
                pairs=len(common),
                saving_pct=100 * (1 - sum(valid[current][k] for k in common) / baseline)
                if baseline
                else None,
                time_ratio=a["seconds"] / b["seconds"],
                attempt_reduction_pct=100
                * (1 - a["mean_attempts"] / b["mean_attempts"])
                if a["mean_attempts"] and b["mean_attempts"]
                else None,
            )
        summary[mode] = values
    return summary


def run(
    manifest: Path, output: Path, workers: int, repetitions: int, modes: list[str]
) -> None:
    if (
        workers not in range(1, 5)
        or repetitions < 1
        or output.resolve().is_relative_to(manifest.resolve().parent)
    ):
        raise ValueError("invalid benchmark settings")
    with manifest.open(encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if r["split"] == "calibration"]
    if not rows:
        raise ValueError("empty calibration")
    output.mkdir(parents=True)
    runs = []
    state = dict(
        manifest_sha256=digest(manifest),
        python=sys.version,
        host=platform.platform(),
        backends={n: asdict(probe(n)) for n in REGISTRY},
        workers=workers,
        profile=PROFILE["version"],
        repetitions=repetitions,
        sample_ms=50,
        split="calibration",
        effort="balanced",
        compatibility="web",
        status="incomplete",
        runs=runs,
    )
    report = output / "strategies.json"
    save(report, state)
    with TemporaryDirectory(dir=output) as tmp:
        source = Path(tmp) / "input"
        source.mkdir()
        for i, r in enumerate(rows):
            path = (manifest.parent / r["path"]).resolve()
            if (
                not path.is_relative_to(manifest.resolve().parent)
                or digest(path) != r["sha256"]
            ):
                raise ValueError("invalid source")
            shutil.copyfile(path, source / (f"{i:04}" + path.suffix))
        for mode in modes:
            for rep in range(repetitions + 1):
                order = STRATEGIES[rep % 3 :] + STRATEGIES[: rep % 3]
                for strategy in order:
                    with TemporaryDirectory(dir=tmp) as target:
                        row = measure(source, Path(target), mode, strategy, workers)
                    if rep:
                        runs.append(dict(row, rep=rep))
                        save(report, state)
    state.update(
        summary=aggregate(runs, len(rows)),
        status="failed"
        if any(r["failures"] or len(r["files"]) != len(rows) for r in runs)
        else "completed",
    )
    save(report, state)
    if state["status"] != "completed":
        raise SystemExit(1)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--manifest", type=Path, default=ROOT / "dataset/manifest.csv")
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--repetitions", type=int, default=3)
    p.add_argument(
        "--modes",
        choices=("visual", "lossless"),
        nargs="+",
        default=["lossless", "visual"],
    )
    args = p.parse_args()
    run(args.manifest, args.output, args.workers, args.repetitions, args.modes)
