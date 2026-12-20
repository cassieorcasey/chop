"""Read-only batch planning and parallel image processing."""

import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, replace
from pathlib import Path
from stat import S_ISDIR, S_ISREG
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Literal, get_args

from PIL import Image, features
from tqdm import tqdm

from .processor import ProcessingOptions, ProcessingResult, process_image

SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp"}
ExistingPolicy = Literal["replace", "skip", "error"]
PlanStatus = Literal["planned", "skipped", "conflict"]


@dataclass(frozen=True)
class ImageJob:
    source: Path
    destination: Path


@dataclass(frozen=True)
class PlannedItem(ImageJob):
    status: PlanStatus
    reason: str | None = None
    attempts: tuple[dict, ...] = ()
    elapsed_seconds: float = 0.0


@dataclass(frozen=True)
class BatchPlan:
    input_dir: Path
    output_dir: Path
    items: tuple[PlannedItem, ...]

    @property
    def jobs(self) -> tuple[ImageJob, ...]:
        return tuple(
            ImageJob(item.source, item.destination)
            for item in self.items
            if item.status == "planned"
        )

    @property
    def planned_count(self) -> int:
        return sum(item.status == "planned" for item in self.items)

    @property
    def skipped_count(self) -> int:
        return sum(item.status == "skipped" for item in self.items)

    @property
    def conflict_count(self) -> int:
        return sum(item.status == "conflict" for item in self.items)


@dataclass(frozen=True)
class ProcessingFailure:
    source: Path
    message: str
    attempts: tuple[dict, ...] = ()
    elapsed_seconds: float = 0.0


@dataclass(frozen=True)
class BatchReport:
    successes: tuple[ProcessingResult, ...]
    failures: tuple[ProcessingFailure, ...]
    elapsed_seconds: float
    skipped: tuple[PlannedItem, ...] = ()
    conflicts: tuple[PlannedItem, ...] = ()

    @property
    def succeeded(self) -> tuple[ProcessingResult, ...]:
        return self.successes

    @property
    def failed(self) -> tuple[ProcessingFailure, ...]:
        return self.failures

    @property
    def input_bytes(self) -> int:
        return sum(result.input_bytes for result in self.successes)

    @property
    def output_bytes(self) -> int:
        return sum(result.output_bytes for result in self.successes)

    @property
    def saved_percent(self) -> float:
        total = self.input_bytes
        return 100 * (total - self.output_bytes) / total if total else 0.0


def _scan(input_dir: Path, output_dir: Path, webp: bool = False) -> list[ImageJob]:
    jobs: list[ImageJob] = []
    pending = [input_dir]
    while pending:
        for entry in pending.pop().iterdir():
            if entry == output_dir or entry.is_symlink():
                continue
            if entry.is_dir():
                if entry.resolve() == entry:
                    pending.append(entry)
            elif (
                entry.suffix.lower() in SUPPORTED_EXTENSIONS
                or (webp and entry.suffix.lower() == ".webp")
            ) and entry.is_file():
                relative = entry.relative_to(input_dir).with_suffix(".webp")
                jobs.append(ImageJob(entry, output_dir / relative))
    return sorted(jobs, key=lambda job: job.source.relative_to(input_dir).as_posix())


def _collision_keys(jobs: list[ImageJob], output_dir: Path) -> set[str]:
    targets = Counter(job.destination.as_posix().casefold() for job in jobs)
    conflicts = {key for key, count in targets.items() if count > 1}
    for job in jobs:
        for parent in job.destination.parents:
            if parent == output_dir:
                break
            key = parent.as_posix().casefold()
            if key in targets:
                conflicts.update((key, job.destination.as_posix().casefold()))
    return conflicts


def _existing_file(job: ImageJob, existing: ExistingPolicy) -> PlannedItem:
    if existing == "skip":
        return PlannedItem(
            job.source, job.destination, "skipped", "target already exists"
        )
    if existing == "error":
        return PlannedItem(
            job.source,
            job.destination,
            "conflict",
            "target already exists (--existing error)",
        )
    return PlannedItem(job.source, job.destination, "planned")


def _inspect_target(job: ImageJob, existing: ExistingPolicy) -> PlannedItem:
    source, target = job.source, job.destination
    if target.resolve() != target or target.is_symlink():
        return PlannedItem(
            source, target, "conflict", "output path redirects to another location"
        )
    try:
        mode = target.stat().st_mode
    except FileNotFoundError:
        return PlannedItem(source, target, "planned")
    except NotADirectoryError:
        return PlannedItem(
            source, target, "conflict", "target parent is not a directory"
        )
    if S_ISDIR(mode):
        return PlannedItem(
            source, target, "conflict", "target path is an existing directory"
        )
    if not S_ISREG(mode):
        return PlannedItem(source, target, "conflict", "target is not a regular file")
    return _existing_file(job, existing)


def plan_batch(
    input_dir: Path,
    output_dir: Path,
    existing: ExistingPolicy = "replace",
    webp: bool = False,
) -> BatchPlan:
    """Inspect paths and classify every source before any worker starts."""
    if existing not in get_args(ExistingPolicy):
        raise ValueError("invalid existing-file policy")
    input_dir, output_dir = input_dir.resolve(), output_dir.resolve()
    if not input_dir.is_dir():
        raise ValueError("input must be an existing directory")
    if input_dir == output_dir:
        raise ValueError("input and output directories must be different")
    if output_dir.exists() and not output_dir.is_dir():
        raise ValueError("output must be a directory")

    jobs = _scan(input_dir, output_dir, webp)
    sources = {j.source.resolve() for j in jobs}
    collisions = _collision_keys(jobs, output_dir)
    items: list[PlannedItem] = []
    for job in jobs:
        if job.destination.resolve() in sources:
            items.append(
                PlannedItem(
                    job.source, job.destination, "conflict", "target is a source"
                )
            )
        elif job.destination.as_posix().casefold() in collisions:
            items.append(
                PlannedItem(
                    job.source,
                    job.destination,
                    "conflict",
                    "source filename collision on target .webp",
                )
            )
        else:
            items.append(_inspect_target(job, existing))
    return BatchPlan(input_dir, output_dir, tuple(items))


def _run_job(
    job: ImageJob, options: ProcessingOptions, existing: ExistingPolicy
) -> ProcessingResult | ProcessingFailure | PlannedItem:
    start = perf_counter()
    result = _process_job(job, options, existing)
    return replace(result, elapsed_seconds=perf_counter() - start)


def _process_job(
    job: ImageJob, options: ProcessingOptions, existing: ExistingPolicy
) -> ProcessingResult | ProcessingFailure | PlannedItem:
    try:
        current = _inspect_target(job, existing)
        if current.status != "planned":
            return current
        if existing == "replace":
            return process_image(job.source, job.destination, options)

        # Publish a complete sibling file atomically only if the final name is still free.
        job.destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=job.destination.parent) as staging:
            staged = Path(staging) / "image.webp"
            result = process_image(job.source, staged, options)
            try:
                # Windows rename refuses an occupied destination. POSIX rename replaces it.
                if os.name == "nt":
                    staged.rename(job.destination)
                else:
                    job.destination.hardlink_to(staged)
            except FileExistsError:
                if job.destination.is_dir():
                    return PlannedItem(
                        job.source,
                        job.destination,
                        "conflict",
                        "target path is an existing directory",
                    )
                return _existing_file(job, existing)
            return replace(result, destination=job.destination)
    except (
        OSError,
        ValueError,
        SyntaxError,
        OverflowError,
        Image.DecompressionBombError,
    ) as error:
        attempts = getattr(error, "attempts", ())
        if str(error) == "not_smaller":
            return PlannedItem(
                job.source, job.destination, "skipped", "not_smaller", attempts
            )
        return ProcessingFailure(
            job.source, f"{type(error).__name__}: {error}", attempts
        )


def run_batch(
    input_dir: Path,
    output_dir: Path,
    options: ProcessingOptions,
    workers: int,
    existing: ExistingPolicy = "replace",
) -> BatchReport:
    """Plan once, execute eligible jobs and include conflicts in the failure count."""
    if workers < 1:
        raise ValueError("workers must be at least 1")
    start = perf_counter()
    plan = plan_batch(input_dir, output_dir, existing, options.mode != "legacy")
    jobs = plan.jobs
    skipped = [item for item in plan.items if item.status == "skipped"]
    conflicts = [item for item in plan.items if item.status == "conflict"]
    successes: list[ProcessingResult] = []
    failures: list[ProcessingFailure] = []
    if jobs:
        if not features.check("webp"):
            raise OSError("this Pillow build lacks WebP support")
        worker_count = min(workers, len(jobs))
        if options.mode != "legacy":
            worker_count = min(worker_count, 4)
        if os.name == "nt":
            worker_count = min(worker_count, 61)
        with ProcessPoolExecutor(max_workers=worker_count) as executor:
            futures = [
                executor.submit(_run_job, job, options, existing) for job in jobs
            ]
            for future in tqdm(
                as_completed(futures),
                total=len(jobs),
                unit="img",
                disable=not sys.stderr.isatty(),
            ):
                result = future.result()
                if isinstance(result, ProcessingResult):
                    successes.append(result)
                elif isinstance(result, ProcessingFailure):
                    failures.append(result)
                elif result.status == "skipped":
                    skipped.append(result)
                else:
                    conflicts.append(result)

    failures.extend(
        ProcessingFailure(item.source, item.reason or "target conflict")
        for item in conflicts
    )
    return BatchReport(
        successes=tuple(sorted(successes, key=lambda item: item.source.as_posix())),
        failures=tuple(sorted(failures, key=lambda item: item.source.as_posix())),
        elapsed_seconds=perf_counter() - start,
        skipped=tuple(sorted(skipped, key=lambda item: item.source.as_posix())),
        conflicts=tuple(sorted(conflicts, key=lambda item: item.source.as_posix())),
    )
