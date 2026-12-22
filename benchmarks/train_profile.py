"""Estimate provisional ranking scores on calibration runs only."""

import argparse
import csv
import json
from collections import defaultdict
from math import log1p
from pathlib import Path
from statistics import median

from src.encoder import load_reference
from src.search import describe

from .run import ROOT, digest, save


def train(run: Path, manifest: Path, output: Path) -> None:
    state = json.loads((run / "run.json").read_bytes())
    if (
        state["status"] != "completed"
        or state["split"] != "calibration"
        or state["schema_version"] != 2
        or state["manifest_sha256"] != digest(manifest)
    ):
        raise ValueError("need matching calibration data")
    with manifest.open(encoding="utf-8-sig") as f:
        groups = {
            r["image_id"]: describe(load_reference(manifest.parent / r["path"]))[
                "group"
            ]
            for r in csv.DictReader(f)
            if r["split"] == "calibration"
        }
    bins = defaultdict(lambda: defaultdict(list))
    journal = run / "candidates.csv"
    with journal.open(encoding="utf8") as f:
        for r in csv.DictReader(f):
            if r["status"] not in ("passed", "rejected"):
                continue
            for group in ("all", groups[r["image_id"]]):
                bins[group][r["format_id"] + ":" + r["params"]].append(r)

    def score(rows: list[dict]) -> float:
        valid = [r for r in rows if r["status"] == "passed"]
        if not valid:
            return -1
        cost = median(
            sum(float(r[k]) for k in ("encode_ms", "decode_ms", "evaluation_ms"))
            for r in rows
        )
        gain = median(1 - int(r["output_bytes"]) / int(r["input_bytes"]) for r in valid)
        return round(
            len(valid) / len(rows) * (1 + max(-0.95, gain)) / (1 + 0.08 * log1p(cost)),
            5,
        )

    scores = {
        group: {k: score(rows) for k, rows in values.items()}
        for group, values in bins.items()
    }
    save(
        output,
        dict(
            version="experimental-" + digest(journal)[:10],
            source_sha256=digest(journal),
            manifest_sha256=digest(manifest),
            backends=state["backends"],
            priority=scores.pop("all"),
            groups=scores,
        ),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--manifest", type=Path, default=ROOT / "dataset/manifest.csv")
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    train(args.run, args.manifest, args.output)
