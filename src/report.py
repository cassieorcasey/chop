"""Atomic schema 2 reports based on reserved paths and actual outputs."""

import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import VERSION
from .batch import BatchReport, PlannedItem, ProcessingFailure
from .codecs import PROFILES, REGISTRY, probe
from .processor import ProcessingOptions, ProcessingResult


def reason(
    item: ProcessingResult | ProcessingFailure | PlannedItem, conflicts: set[Path]
) -> str:
    if isinstance(item, ProcessingResult):
        return "ok"
    if isinstance(item, PlannedItem):
        return "not_smaller" if item.reason == "not_smaller" else "target_exists"
    msg = item.message
    if msg.startswith("codec_unavailable:"):
        return "codec_unavailable"
    if "target already exists" in msg:
        return "target_exists"
    if item.source in conflicts:
        return "target_conflict"
    for code in (
        "unsupported_input",
        "unsupported_metadata",
        "quality_unmet",
        "resource_limit",
        "encode_failed",
        "verification_failed",
        "write_failed",
        "codec_incompatible",
        "codec_unavailable",
        "target_conflict",
        "encode_timeout",
        "decode_timeout",
        "format_mismatch",
    ):
        if msg.endswith(code):
            return code
    if msg.startswith(("PermissionError", "FileExistsError", "NotADirectoryError")):
        return "write_failed"
    return "decode_failed"


def write_report(
    path: Path, report: BatchReport, source: Path, options: ProcessingOptions
) -> None:
    plan = report.plan
    if not plan:
        raise ValueError("missing plan")

    def relative(p: Path) -> str:
        return p.relative_to(plan.output_dir).as_posix()

    by_path = {job.source: job for job in plan.items}
    conflicts = {item.source for item in report.conflicts}
    items = []
    for status, group in (
        ("success", report.successes),
        ("skipped", report.skipped),
        ("failed", report.failures),
    ):
        for item in group:
            job = by_path[item.source]
            info = item.search or {}
            chosen = next((a for a in item.attempts if a.get("selected")), None)
            name = chosen["format_id"] if chosen else getattr(item, "format_id", None)
            dest = (
                item.destination
                if isinstance(item, ProcessingResult)
                else job.destination
                if options.requested_format != "auto"
                else None
            )
            try:
                size = item.source.stat().st_size
            except OSError:
                size = None
            items.append(
                dict(
                    source=item.source.relative_to(source).as_posix(),
                    destination=relative(dest) if dest else None,
                    status=status,
                    reason_code=reason(item, conflicts),
                    input_bytes=getattr(item, "input_bytes", size),
                    output_bytes=getattr(item, "output_bytes", None),
                    elapsed_seconds=item.elapsed_seconds,
                    mode=options.mode,
                    transformed=getattr(item, "transformed", None),
                    requested_format=options.requested_format,
                    compatibility=options.compatibility,
                    possible_destinations=[relative(p) for p in job.targets],
                    existing_alternatives=[
                        relative(p) for p in job.targets if p != dest and p.is_file()
                    ],
                    format_id=name,
                    extension=REGISTRY[name].extension if name else None,
                    selected_coding_mode=chosen["mode"]
                    if chosen
                    else "legacy"
                    if name
                    else None,
                    attempt_count=len(item.attempts),
                    candidate_count=len(item.attempts),
                    candidate_budget=info.get("candidate_budget", 0),
                    selected=chosen,
                    attempts=item.attempts,
                    strategy=options.strategy,
                    features=info.get("features"),
                    stop_reason=info.get("stop_reason"),
                    skipped_candidates=info.get("skipped_candidates", []),
                    skipped_codecs={
                        **(report.skipped_codecs or {}),
                        **info.get("skipped_codecs", {}),
                    },
                    verification_ms=info.get("verification_ms"),
                )
            )
    thresholds_version = profile_version = None
    if options.mode != "legacy":
        from .quality import QualityThresholds
        from .search import PROFILE

        thresholds_version = QualityThresholds().version
        profile_version = (
            PROFILE["version"] if options.requested_format == "auto" else "manual-1"
        )
    data = dict(
        counts={
            s: sum(r["status"] == s for r in items)
            for s in ("success", "skipped", "failed")
        },
        schema_version=2,
        version=VERSION,
        requested_format=options.requested_format,
        compatibility=options.compatibility,
        strategy=options.strategy,
        codec_availability={
            n: asdict(
                probe(
                    n,
                    n == options.requested_format
                    or options.requested_format == "auto"
                    and n in PROFILES[options.compatibility],
                )
            )
            for n in REGISTRY
        },
        skipped_codecs=report.skipped_codecs,
        formats=dict(Counter(item.format_id for item in report.successes)),
        thresholds_version=thresholds_version,
        profile_version=profile_version,
        mode=options.mode,
        effort=options.effort,
        metadata=options.metadata,
        elapsed_seconds=report.elapsed_seconds,
        input_bytes=report.input_bytes,
        output_bytes=report.output_bytes,
        items=sorted(items, key=lambda r: r["source"]),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
