"""Directory discovery and parallel image processing."""

import os
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from PIL import Image
from tqdm import tqdm

from .processor import ProcessingOptions, ProcessingResult, process_image

SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp"}


@dataclass(frozen=True)
class _ImageJob:
    source: Path
    destination: Path


@dataclass(frozen=True)
class ProcessingFailure:
    source: Path
    message: str


@dataclass(frozen=True)
class BatchReport:
    successes: tuple[ProcessingResult, ...]
    failures: tuple[ProcessingFailure, ...]
    elapsed_seconds: float


def _scan(input_dir: Path, output_dir: Path) -> list[_ImageJob]:
    jobs: list[_ImageJob] = []
    pending = [input_dir]
    while pending:
        for entry in pending.pop().iterdir():
            if entry == output_dir or entry.is_symlink():
                continue
            if entry.is_dir():
                if entry.resolve() == entry:
                    pending.append(entry)
            elif entry.suffix.lower() in SUPPORTED_EXTENSIONS and entry.is_file():
                relative = entry.relative_to(input_dir).with_suffix(".webp")
                jobs.append(_ImageJob(entry, output_dir / relative))
    return sorted(jobs, key=lambda job: job.source)


def _run_job(job: _ImageJob, options: ProcessingOptions) -> ProcessingResult | ProcessingFailure:
    try:
        if job.destination.resolve() != job.destination:
            raise ValueError("output path redirects to another location")
        return process_image(job.source, job.destination, options)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        return ProcessingFailure(job.source, f"{type(error).__name__}: {error}")


def run_batch(
    input_dir: Path, output_dir: Path, options: ProcessingOptions, workers: int
) -> BatchReport:
    """Convert supported files while isolating per-image failures."""
    if workers < 1:
        raise ValueError("workers must be at least 1")
    start = perf_counter()
    input_dir, output_dir = input_dir.resolve(), output_dir.resolve()
    if input_dir == output_dir:
        raise ValueError("input and output directories must be different")

    destinations: dict[str, list[_ImageJob]] = defaultdict(list)
    for job in _scan(input_dir, output_dir):
        destinations[str(job.destination).casefold()].append(job)

    conflicts = {key for key, group in destinations.items() if len(group) > 1}
    for key, group in destinations.items():
        relative = group[0].destination.relative_to(output_dir)
        for parent in relative.parents:
            parent_key = str(output_dir / parent).casefold()
            if parent_key in destinations:
                conflicts.update((key, parent_key))

    jobs: list[_ImageJob] = []
    failures: list[ProcessingFailure] = []
    for key, group in destinations.items():
        if key in conflicts:
            failures.extend(
                ProcessingFailure(job.source, f"output collision at {job.destination}")
                for job in group
            )
        else:
            jobs.extend(group)

    successes: list[ProcessingResult] = []
    if jobs:
        worker_count = min(workers, len(jobs))
        if os.name == "nt":
            worker_count = min(worker_count, 61)
        with ProcessPoolExecutor(max_workers=worker_count) as executor:
            futures = [executor.submit(_run_job, job, options) for job in jobs]
            for future in tqdm(
                as_completed(futures), total=len(jobs), unit="img", disable=not sys.stderr.isatty()
            ):
                result = future.result()
                if isinstance(result, ProcessingResult):
                    successes.append(result)
                else:
                    failures.append(result)

    return BatchReport(
        tuple(sorted(successes, key=lambda item: item.source)),
        tuple(sorted(failures, key=lambda item: item.source)),
        perf_counter() - start,
    )
