"""Command-line argument validation and reporting."""

import argparse
import os
import sys
from collections.abc import Sequence
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from typing import get_args

from PIL import Image

from .batch import BatchPlan, BatchReport, ExistingPolicy, plan_batch, run_batch
from .processor import ProcessingOptions, load_png_watermark


def _watermark_option(value: str | None) -> Path | str | None:
    if value is None:
        return None
    path = Path(value).expanduser()
    if path.suffix.lower() == ".png" or path.is_file():
        path = path.resolve(strict=True)
        load_png_watermark(path)
        return path
    return value


def _print_plan(plan: BatchPlan) -> None:
    limit = 50
    for item in plan.items[:limit]:
        source = item.source.relative_to(plan.input_dir).as_posix()
        target = item.destination.relative_to(plan.output_dir).as_posix()
        reason = f" ({item.reason})" if item.reason else ""
        print(f"[{item.status.upper()}] {source} -> {target}{reason}")
    if len(plan.items) > limit:
        print(f"... {len(plan.items) - limit} more items hidden")
    print(
        f"Planned: {plan.planned_count} | Skipped: {plan.skipped_count} "
        f"| Conflicts: {plan.conflict_count}"
    )


def _print_summary(report: BatchReport) -> None:
    for failure in report.failures:
        print(f"{failure.source}: {failure.message}", file=sys.stderr)

    input_bytes = report.input_bytes
    output_bytes = report.output_bytes
    saved_bytes = input_bytes - output_bytes
    print(
        f"Succeeded: {len(report.successes)} | Failed: {len(report.failures)} "
        f"| Skipped: {len(report.skipped)}"
    )
    print(f"Size: {input_bytes / 1_000_000:.3f} MB -> {output_bytes / 1_000_000:.3f} MB")
    print(f"Savings: {saved_bytes / 1_000_000:.3f} MB ({report.saved_percent:.2f}%)")
    print(f"Duration: {report.elapsed_seconds:.2f} s")


def main(argv: Sequence[str] | None = None) -> int:
    """Validate CLI options, run the batch and return an exit code."""
    parser = argparse.ArgumentParser(description="Resize images and convert them to WebP.")
    parser.add_argument("--version", action="version", version="Chop (Slice 0.2.1)")
    parser.add_argument("-i", "--input", required=True, type=Path, help="source directory")
    parser.add_argument("-o", "--output", type=Path, default=Path("output"), help="target directory")
    parser.add_argument("--max-width", type=int, default=1920, help="maximum image width in pixels")
    parser.add_argument("--quality", type=int, default=82, help="WebP quality (1-100)")
    parser.add_argument("--watermark", help="transparent PNG path or text")
    parser.add_argument("--opacity", type=float, default=0.35, help="watermark opacity (0-1)")
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 1, help="worker processes")
    parser.add_argument("--dry-run", action="store_true", help="preview up to 50 mappings and totals")
    parser.add_argument(
        "--existing",
        choices=get_args(ExistingPolicy),
        default="replace",
        help="policy for existing WebP files (default: replace)",
    )
    args = parser.parse_args(argv)

    try:
        input_dir = args.input.expanduser().resolve(strict=True)
        output_dir = args.output.expanduser().resolve()
        if not input_dir.is_dir():
            raise ValueError("--input must be a directory")
        if output_dir.exists() and not output_dir.is_dir():
            raise ValueError("--output must be a directory")
        if input_dir == output_dir:
            raise ValueError("--input and --output must be different directories")
        if args.workers < 1:
            raise ValueError("--workers must be at least 1")
        options = ProcessingOptions(
            max_width=args.max_width,
            quality=args.quality,
            watermark=_watermark_option(args.watermark),
            opacity=args.opacity,
        )
    except PermissionError as error:
        print(f"Batch error: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError, SyntaxError, Image.DecompressionBombError) as error:
        parser.error(str(error))

    try:
        if args.dry_run:
            plan = plan_batch(input_dir, output_dir, args.existing)
            _print_plan(plan)
            return int(plan.conflict_count > 0)
        report = run_batch(input_dir, output_dir, options, args.workers, args.existing)
    except ValueError as error:
        parser.error(str(error))
    except (OSError, BrokenProcessPool) as error:
        print(f"Batch error: {error}", file=sys.stderr)
        return 1

    _print_summary(report)
    return int(bool(report.failures))
