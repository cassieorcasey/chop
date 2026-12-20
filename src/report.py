"""Atomic batch reports."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from .batch import BatchReport
from .processor import ProcessingOptions


def write_report(
    path: Path, report: BatchReport, source: Path, options: ProcessingOptions
) -> None:
    items = []
    for status, group in (
        ("success", report.successes),
        ("skipped", report.skipped),
        ("failed", report.failures),
    ):
        for item in group:
            relative = item.source.relative_to(source)
            reason = getattr(item, "reason", getattr(item, "message", ""))
            code = "ok"
            if status == "skipped":
                code = "not_smaller" if reason == "not_smaller" else "target_exists"
            if status == "failed":
                code = (
                    "target_conflict"
                    if any(x.source == item.source for x in report.conflicts)
                    else "decode_failed"
                )
                for value in (
                    "unsupported_input",
                    "unsupported_metadata",
                    "quality_unmet",
                    "resource_limit",
                    "encode_failed",
                    "verification_failed",
                    "write_failed",
                ):
                    if reason.endswith(value):
                        code = value
                if reason.startswith(
                    ("PermissionError", "FileExistsError", "NotADirectoryError")
                ):
                    code = "write_failed"
            try:
                size = item.source.stat().st_size
            except OSError:
                size = None
            items.append(
                dict(
                    source=relative.as_posix(),
                    destination=relative.with_suffix(".webp").as_posix(),
                    status=status,
                    reason_code=code,
                    input_bytes=getattr(item, "input_bytes", size),
                    elapsed_seconds=item.elapsed_seconds,
                    mode=options.mode,
                    attempt_count=len(item.attempts),
                    selected=next(
                        (a for a in item.attempts if a.get("selected")), None
                    ),
                    output_bytes=getattr(item, "output_bytes", None),
                    transformed=getattr(item, "transformed", None),
                    attempts=item.attempts,
                )
            )
    data = dict(
        counts={
            s: sum(r["status"] == s for r in items)
            for s in ("success", "skipped", "failed")
        },
        schema_version=1,
        version="Slice 1.0",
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
