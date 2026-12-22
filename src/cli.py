"""Command-line argument validation and reporting."""

import argparse
import os
import sys
from collections.abc import Sequence
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from typing import get_args

from PIL import Image

from . import VERSION
from .batch import (
    BatchPlan,
    BatchReport,
    ExistingPolicy,
    plan_batch,
    run_batch,
    validate_report,
)
from .codecs import PROFILES, REGISTRY, eligible, normalize, probe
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
        target = ", ".join(
            p.relative_to(plan.output_dir).as_posix() for p in item.targets
        )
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
    print(
        f"Size: {input_bytes / 1_000_000:.3f} MB -> {output_bytes / 1_000_000:.3f} MB"
    )
    print(f"Savings: {saved_bytes / 1_000_000:.3f} MB ({report.saved_percent:.2f}%)")
    print(f"Duration: {report.elapsed_seconds:.2f} s")


def main(argv: Sequence[str] | None = None) -> int:
    """Validate CLI options, run the batch and return an exit code."""
    parser = argparse.ArgumentParser(description="Resize and compress static images.")
    parser.add_argument("--version", action="version", version=f"Chop ({VERSION})")
    parser.add_argument("source_dir", nargs="?", type=Path)
    parser.add_argument("target_dir", nargs="?", type=Path)
    parser.add_argument("-i", "--input", type=Path, help="source directory")
    parser.add_argument(
        "-o", "--output", type=Path, default=Path("output"), help="target directory"
    )
    parser.add_argument(
        "--max-width", type=int, default=None, help="maximum image width in pixels"
    )
    parser.add_argument(
        "--quality", type=int, default=None, help="WebP quality (1-100)"
    )
    parser.add_argument("--watermark", help="transparent PNG path or text")
    parser.add_argument(
        "--opacity", type=float, default=0.35, help="watermark opacity (0-1)"
    )
    parser.add_argument(
        "--workers", type=int, default=os.cpu_count() or 1, help="worker processes"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="preview up to 50 mappings and totals"
    )
    parser.add_argument(
        "--existing",
        choices=get_args(ExistingPolicy),
        default="replace",
        help="policy for existing files (default: replace)",
    )
    parser.add_argument(
        "--mode",
        choices=["lossless", "visual"],
        help="verified compression (visual thresholds experimental)",
    )
    parser.add_argument("--effort", choices=["fast", "balanced", "max"])
    parser.add_argument("--metadata", choices=["preserve", "strip"])
    parser.add_argument("--if-not-smaller", choices=["keep", "skip"])
    parser.add_argument("--report-json", type=Path)
    parser.add_argument("--list-formats", action="store_true")
    parser.add_argument("--format", type=normalize, choices=[*REGISTRY, "auto"])
    parser.add_argument("--compatibility", choices=list(PROFILES))
    parser.add_argument("--strategy", choices=["exhaustive", "adaptive"])
    args = parser.parse_args(argv)
    if args.list_formats:
        for n in REGISTRY:
            c = probe(n)
            print(
                f"{n} {c.extension} available={c.available} "
                f"encoder={c.encoder} decoder={c.decoder} "
                f"alpha={c.supports_alpha} lossless={c.can_lossless} "
                f"lossy={c.can_lossy} "
                f"{c.backend} {c.backend_version or '-'} {c.reason}"
            )
        return 0
    if args.format and not args.mode:
        parser.error("--format requires --mode")
    if (args.strategy or args.compatibility) and args.format != "auto":
        parser.error("--strategy and --compatibility require --format auto")
    if args.mode == "lossless" and args.format in ("jpeg", "avif"):
        parser.error("codec_incompatible: no verified lossless profile")
    if args.strategy == "adaptive":
        print("Experimental adaptive search", file=sys.stderr)
    if args.source_dir:
        if (
            args.input
            or not args.mode
            or (args.target_dir and args.output != Path("output"))
        ):
            parser.error("use positional paths only with --mode and without -i/-o")
        args.input = args.source_dir
        if args.target_dir:
            args.output = args.target_dir
    if not args.input:
        parser.error("--input is required")
    if args.mode and args.quality is not None:
        parser.error("--quality requires legacy mode")
    if not args.mode and (args.effort or args.metadata or args.if_not_smaller):
        parser.error("quality policies require --mode")
    if args.mode:
        try:
            from importlib import import_module

            import_module(".quality", __package__)
        except ImportError:
            print(
                "Run python -m pip install -r requirements-quality.txt",
                file=sys.stderr,
            )
            return 1
        if args.mode == "visual":
            print(
                "Experimental visual thresholds, pending human review", file=sys.stderr
            )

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
            max_width=(
                args.max_width
                if args.max_width is not None
                else (16383 if args.mode else 1920)
            ),
            mode=args.mode or "legacy",
            requested_format=args.format or "webp",
            compatibility=args.compatibility or "universal",
            strategy=args.strategy or "exhaustive",
            effort=args.effort or "balanced",
            metadata=args.metadata or "preserve",
            if_not_smaller=args.if_not_smaller or "skip",
            quality=82 if args.quality is None else args.quality,
            watermark=_watermark_option(args.watermark),
            opacity=args.opacity,
        )
    except PermissionError as error:
        print(f"Batch error: {error}", file=sys.stderr)
        return 1
    except (
        OSError,
        ValueError,
        RuntimeError,
        SyntaxError,
        Image.DecompressionBombError,
    ) as error:
        parser.error(str(error))

    try:
        if args.report_json:
            path = args.report_json.expanduser().absolute()
            if (
                path.suffix.lower() != ".json"
                or path.resolve() != path
                or path.is_symlink()
                or path.is_dir()
                or path == output_dir
                or path in output_dir.parents
            ):
                parser.error("invalid report path")
            if any(p.is_file() for p in path.parents):
                parser.error("report parent is not a directory")
        if args.dry_run:
            names, excluded = eligible(
                options.requested_format, options.mode, options.compatibility, False
            )
            if not names:
                raise OSError("codec_unavailable: " + str(excluded))
            plan = plan_batch(
                input_dir, output_dir, args.existing, bool(args.mode), names
            )
            if args.report_json:
                validate_report(plan, path)
            if args.format:
                print("Formats: " + ", ".join(names))
            _print_plan(plan)
            return int(plan.conflict_count > 0)
        report = run_batch(
            input_dir,
            output_dir,
            options,
            args.workers,
            args.existing,
            path if args.report_json else None,
        )
        if args.report_json:
            from .report import write_report

            write_report(path, report, input_dir, options)
    except ValueError as error:
        parser.error(str(error))
    except (OSError, BrokenProcessPool) as error:
        print(f"Batch error: {error}", file=sys.stderr)
        return 1

    _print_summary(report)
    return int(bool(report.failures))
