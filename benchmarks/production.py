"""Measure the full production pipeline on a separate calibration copy."""

import argparse, csv, os, shutil, threading, platform
from pathlib import Path
from tempfile import TemporaryDirectory
from statistics import median
from time import perf_counter
from src.processor import ProcessingOptions
from src.batch import run_batch
from .run import ROOT, digest, save, monitor, Row


def run(manifest: Path, output: Path, repetitions: int, workers: list[int]) -> None:
    if (
        output.resolve().is_relative_to(manifest.resolve().parent)
        or repetitions < 1
        or not workers
        or min(workers) < 1
    ):
        raise ValueError("invalid run parameters")
    with manifest.open(encoding="utf-8-sig") as f:
        samples = [s for s in csv.DictReader(f) if s["split"] == "calibration"]
    if not samples:
        raise ValueError("empty calibration")
    output.mkdir(parents=True)
    runs = []
    state = dict(
        host=platform.platform(),
        manifest_sha256=digest(manifest),
        runs=runs,
        status="incomplete",
        sample_ms=50,
    )
    save(output / "production.json", state)
    with TemporaryDirectory(dir=output) as temp:
        root = Path(temp) / "input"
        root.mkdir()
        for j, item in enumerate(samples):
            src = (manifest.parent / item["path"]).resolve()
            if (
                not src.is_relative_to(manifest.resolve().parent)
                or digest(src) != item["sha256"]
            ):
                raise ValueError("invalid source")
            shutil.copyfile(src, root / (f"sample{j:04}" + src.suffix))
        for count in dict.fromkeys(workers):
            for mode in ("lossless", "visual"):
                times = []
                for rep in range(repetitions + 1):
                    with TemporaryDirectory(dir=temp) as target:
                        result: Row = dict(
                            mode=mode,
                            requested_workers=count,
                            workers=min(4, len(samples), count),
                            rep=rep,
                        )
                        stop = threading.Event()
                        thread = threading.Thread(
                            target=monitor, args=(stop, result, 50), daemon=True
                        )
                        thread.start()
                        start = perf_counter()
                        try:
                            report = run_batch(
                                root,
                                Path(target),
                                ProcessingOptions(
                                    mode=mode, max_width=16383, if_not_smaller="keep"
                                ),
                                count,
                            )
                        finally:
                            stop.set()
                            thread.join()
                        if rep == 0:
                            continue
                        elapsed = perf_counter() - start
                        times.append(elapsed)
                        result.update(
                            seconds=elapsed,
                            throughput=len(report.successes) / elapsed,
                            failed=len(report.failures),
                            succeeded=len(report.successes),
                            input_bytes=report.input_bytes,
                            output_bytes=report.output_bytes,
                            files=[
                                dict(
                                    source=r.source.name,
                                    bytes=r.output_bytes,
                                    elapsed=r.elapsed_seconds,
                                    attempts=r.attempts,
                                )
                                for r in report.successes
                            ],
                        )
                        runs.append(result)
                        save(output / "production.json", state)
                state[f"{mode}-{count}-median_seconds"] = median(times)
    state["status"] = "failed" if any(r["failed"] for r in runs) else "completed"
    save(output / "production.json", state)
    if state["status"] == "failed":
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=ROOT / "dataset/manifest.csv")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument(
        "--workers", type=int, nargs="+", default=[1, 2, 4, os.cpu_count() or 1]
    )
    args = parser.parse_args()
    run(args.manifest, args.output, args.repetitions, args.workers)
