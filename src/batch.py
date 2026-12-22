"""Read-only batch planning and parallel image processing."""

import os
import sys
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from stat import S_ISDIR, S_ISREG
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Literal, get_args

from PIL import Image
from tqdm import tqdm

from .codecs import REGISTRY, eligible
from .processor import ProcessingOptions, ProcessingResult, process_image

SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp"}
ExistingPolicy = Literal["replace", "skip", "error"]
PlanStatus = Literal["planned", "skipped", "conflict"]


@dataclass(frozen=True)
class ImageJob:
    source: Path
    destination: Path
    alternatives: tuple[Path, ...] = field(default=(), kw_only=True)

    @property
    def targets(self) -> tuple[Path, ...]:
        return (self.destination, *self.alternatives)


@dataclass(frozen=True)
class PlannedItem(ImageJob):
    status: PlanStatus
    reason: str | None = None
    attempts: tuple[dict, ...] = ()
    elapsed_seconds: float = 0.0
    search: dict | None = None


@dataclass(frozen=True)
class BatchPlan:
    input_dir: Path
    output_dir: Path
    items: tuple[PlannedItem, ...]

    @property
    def jobs(self) -> tuple[ImageJob, ...]:
        return tuple(
            ImageJob(item.source, item.destination, alternatives=item.alternatives)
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
    search: dict | None = None


@dataclass(frozen=True)
class BatchReport:
    successes: tuple[ProcessingResult, ...]
    failures: tuple[ProcessingFailure, ...]
    elapsed_seconds: float
    skipped: tuple[PlannedItem, ...] = ()
    conflicts: tuple[PlannedItem, ...] = ()
    plan: BatchPlan | None = None
    skipped_codecs: dict | None = None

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


def _scan(
    input_dir: Path, output_dir: Path, webp: bool, formats: tuple[str, ...]
) -> list[ImageJob]:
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
                base = output_dir / entry.relative_to(input_dir)
                targets = tuple(
                    base.with_suffix(REGISTRY[n].extension) for n in formats
                )
                jobs.append(ImageJob(entry, targets[0], alternatives=targets[1:]))
    return sorted(jobs, key=lambda job: job.source.relative_to(input_dir).as_posix())


def _collision_keys(jobs: list[ImageJob], output_dir: Path) -> set[str]:
    paths = [p for job in jobs for p in job.targets]
    targets = Counter(p.as_posix().casefold() for p in paths)
    conflicts = {k for k, n in targets.items() if n > 1}
    for path in paths:
        for parent in path.parents:
            if parent == output_dir:
                break
            key = parent.as_posix().casefold()
            if key in targets:
                conflicts.update((key, path.as_posix().casefold()))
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


def inspect_job(job: ImageJob, existing: ExistingPolicy) -> PlannedItem:
    checks = [_inspect_target(ImageJob(job.source, p), existing) for p in job.targets]
    worst = max(
        checks, key=lambda r: {"planned": 0, "skipped": 1, "conflict": 2}[r.status]
    )
    return replace(worst, destination=job.destination, alternatives=job.alternatives)


@contextmanager
def stem_lock(job: ImageJob) -> Iterator[None]:
    lock = job.destination.with_name(
        "." + job.destination.stem.casefold() + ".chop-lock"
    )
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise OSError("target_conflict") from exc
    try:
        yield
    finally:
        lock.rmdir()


def plan_batch(
    input_dir: Path,
    output_dir: Path,
    existing: ExistingPolicy = "replace",
    webp: bool = False,
    formats: tuple[str, ...] = ("webp",),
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

    if not formats:
        raise ValueError("no eligible formats")
    jobs = _scan(input_dir, output_dir, webp, formats)
    sources = {j.source.resolve().as_posix().casefold() for j in jobs}
    collisions = _collision_keys(jobs, output_dir)
    items = []
    for job in jobs:
        reason = None
        if any(t.resolve().as_posix().casefold() in sources for t in job.targets):
            reason = "target is a source"
        elif any(t.as_posix().casefold() in collisions for t in job.targets):
            reason = "source filename collision on target " + (
                job.destination.suffix if not job.alternatives else "set"
            )
        if reason:
            items.append(
                PlannedItem(
                    job.source,
                    job.destination,
                    "conflict",
                    reason,
                    alternatives=job.alternatives,
                )
            )
        else:
            items.append(inspect_job(job, existing))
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
        current = inspect_job(job, existing)
        if current.status != "planned":
            return current
        job.destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=job.destination.parent) as staging:
            staged = Path(staging) / ("image" + job.destination.suffix)
            result = process_image(job.source, staged, options)
            target = job.destination.with_suffix(result.destination.suffix)
            if target not in job.targets:
                raise OSError("target_conflict")
            with stem_lock(job) if options.mode != "legacy" else nullcontext():
                current = inspect_job(job, existing)
                if current.status != "planned":
                    return replace(
                        current, attempts=result.attempts, search=result.search
                    )
                try:
                    if existing == "replace":
                        result.destination.replace(target)
                    elif os.name == "nt":
                        result.destination.rename(target)
                    else:
                        target.hardlink_to(result.destination)
                except FileExistsError:
                    late = inspect_job(job, existing)
                    if late.status == "planned":
                        raise OSError("write_failed") from None
                    return replace(late, attempts=result.attempts, search=result.search)
                except OSError:
                    return ProcessingFailure(
                        job.source,
                        "write_failed",
                        result.attempts,
                        search=result.search,
                    )
                return replace(result, destination=target)
    except (
        OSError,
        ValueError,
        SyntaxError,
        RuntimeError,
        OverflowError,
        Image.DecompressionBombError,
    ) as error:
        attempts = getattr(error, "attempts", ())
        if str(error) == "not_smaller":
            return PlannedItem(
                job.source,
                job.destination,
                "skipped",
                "not_smaller",
                attempts,
                search=getattr(error, "search", None),
            )
        return ProcessingFailure(
            job.source,
            f"{type(error).__name__}: {error}",
            attempts,
            search=getattr(error, "search", None),
        )


def validate_report(plan: BatchPlan, path: Path) -> None:
    target = path.resolve()
    for item in plan.items:
        for p in (item.source, *item.targets):
            if (
                target == p
                or p in target.parents
                or target in p.parents
                or (target.is_file() and p.is_file() and target.samefile(p))
            ):
                raise ValueError("report conflicts with source or target")


def run_batch(
    input_dir: Path,
    output_dir: Path,
    options: ProcessingOptions,
    workers: int,
    existing: ExistingPolicy = "replace",
    report_path: Path | None = None,
) -> BatchReport:
    """Plan once, execute eligible jobs and include conflicts in the failure count."""
    if workers < 1:
        raise ValueError("workers must be at least 1")
    start = perf_counter()
    names, excluded = eligible(
        options.requested_format, options.mode, options.compatibility
    )
    if not names:
        message = "codec_unavailable: " + str(excluded)
        if report_path is None or options.requested_format == "auto":
            raise OSError(message)
        unavailable = plan_batch(
            input_dir, output_dir, existing, True, (options.requested_format,)
        )
        validate_report(unavailable, report_path)
        if not unavailable.items:
            raise OSError(message)
        return BatchReport(
            (),
            tuple(ProcessingFailure(i.source, message) for i in unavailable.items),
            perf_counter() - start,
            plan=unavailable,
            skipped_codecs=excluded,
        )
    options = replace(options, active_codecs=names)
    plan = plan_batch(input_dir, output_dir, existing, options.mode != "legacy", names)
    if report_path:
        validate_report(plan, report_path)
    jobs = plan.jobs
    skipped = [item for item in plan.items if item.status == "skipped"]
    conflicts = [item for item in plan.items if item.status == "conflict"]
    successes: list[ProcessingResult] = []
    failures: list[ProcessingFailure] = []
    if jobs:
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
        ProcessingFailure(
            item.source,
            item.reason or "target conflict",
            item.attempts,
            item.elapsed_seconds,
            item.search,
        )
        for item in conflicts
    )
    return BatchReport(
        plan=plan,
        skipped_codecs=excluded,
        successes=tuple(sorted(successes, key=lambda item: item.source.as_posix())),
        failures=tuple(sorted(failures, key=lambda item: item.source.as_posix())),
        elapsed_seconds=perf_counter() - start,
        skipped=tuple(sorted(skipped, key=lambda item: item.source.as_posix())),
        conflicts=tuple(sorted(conflicts, key=lambda item: item.source.as_posix())),
    )
