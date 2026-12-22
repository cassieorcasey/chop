"""Aggregate stable cross-codec trials using matched image pairs."""

import csv
import json
import os
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

import numpy as np

from .run import Row, save


def compare(run: Path, state: Row, rows: list[Row]) -> None:
    groups = defaultdict(list)
    for row in rows:
        groups[row["image_id"], row["candidate_id"]].append(row)
    images = {
        i: dict(image_id=i, profiles=[], category="error")
        for i in state["source_hashes"]
    }
    expected = 1 if state["smoke"] else state["config"]["repetitions"]
    for (i, key), trials in sorted(groups.items()):
        r = trials[0]
        x = images[i]
        x.update(
            input_bytes=int(r["input_bytes"]),
            category=r["category"],
            format=r["format"],
        )
        if (
            len(trials) != expected
            or len({(a["status"], a["output_bytes"], a["reason_code"]) for a in trials})
            != 1
            or r["status"] not in ("passed", "rejected")
        ):
            continue
        n = int(r["output_bytes"])
        p = dict(
            id=key,
            codec=r["format_id"],
            mode=r["coding_mode"],
            params=json.loads(r["params"]),
            bytes=n,
            saving=100 * (1 - n / x["input_bytes"]),
            passed=r["status"] == "passed",
            ssim=float(r["ssim"]) if r["ssim"] else None,
            **{
                k: median(float(a[k]) for a in trials)
                for k in ("encode_ms", "decode_ms", "evaluation_ms")
            },
        )
        x["profiles"].append(p)
    data = list(images.values())
    review = set()
    stats = {}
    for mode in ("visual", "lossless"):
        for x in data:
            options = [p for p in x["profiles"] if p["mode"] == mode]
            frontier = [
                p for p in options if p["ssim"] is not None or mode == "lossless"
            ]

            def dominates(a: Row, b: Row) -> bool:
                u, v = a["ssim"] or 0, b["ssim"] or 0
                return (
                    a["bytes"] <= b["bytes"]
                    and u >= v
                    and (a["bytes"], u) != (b["bytes"], v)
                )

            x[mode + "_pareto"] = [
                p["id"] for p in frontier if not any(dominates(q, p) for q in frontier)
            ]
            for codec in [*state["backends"], "best"]:
                group = [p for p in options if codec == "best" or p["codec"] == codec]
                passed = [p for p in group if p["passed"]]
                if passed:
                    best = min(passed, key=lambda p: p["bytes"])
                    x[mode + "_" + codec] = best
                    review.add((x["image_id"], best["id"]))
                if mode == "visual" and codec != "best":
                    failed = [
                        p for p in group if not p["passed"] and p["ssim"] is not None
                    ]
                    if failed:
                        review.add(
                            (x["image_id"], max(failed, key=lambda p: p["ssim"])["id"])
                        )
                    if group:
                        review.add(
                            (
                                x["image_id"],
                                max(group, key=lambda p: p["ssim"] or -1)["id"],
                            )
                        )
        for codec in [*state["backends"], "best"]:
            label = mode + "_" + codec
            valid = [x for x in data if label in x]
            paired = [x for x in valid if mode + "_webp" in x]
            n = sum(x["input_bytes"] for x in valid)
            base = sum(x[mode + "_webp"]["bytes"] for x in paired)
            cost = [x[label]["encode_ms"] for x in valid]
            stats[label] = dict(
                valid=len(valid),
                coverage=len(valid) / len(data),
                smaller=sum(x[label]["bytes"] < x["input_bytes"] for x in valid)
                / len(data),
                saving=100 * (1 - sum(x[label]["bytes"] for x in valid) / n)
                if n
                else None,
                practical=100
                * (1 - sum(min(x[label]["bytes"], x["input_bytes"]) for x in valid) / n)
                if n
                else None,
                paired=len(paired),
                vs_webp=100 * (1 - sum(x[label]["bytes"] for x in paired) / base)
                if base
                else None,
                median_ms=median(cost) if cost else None,
                p95_ms=float(np.percentile(cost, 95)) if cost else None,
                winners=dict(Counter(x[label]["id"] for x in valid)),
            )
    path = run / "review.csv"
    if not path.exists():
        pairs = sorted(review)
        random.Random(state["config"]["seed"]).shuffle(pairs)
        with path.open("w", encoding="utf8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "blind_id",
                    "image_id",
                    "candidate_id",
                    "reviewer",
                    "location",
                    "artifact",
                    "status",
                ]
            )
            for j, (i, k) in enumerate(pairs):
                writer.writerow([f"B{j:04}", i, k, "", "", "", ""])
    with path.open(encoding="utf8") as f:
        labels = Counter(r["status"] or "pending" for r in csv.DictReader(f))
    save(
        run / "results.json",
        dict(
            images=data,
            summary=stats,
            review=dict(labels),
            statuses=dict(Counter(r["status"] for r in rows)),
        ),
    )
    lines = [
        "# Multi-format · " + state["split"],
        "",
        f"{len(data)} sources. Review {dict(labels)}. "
        "Visual rows measure lossy candidates only. Times cover winning encodes.",
        "",
        "|Mode and codec|Valid|Savings %|Practical %|Pairs|vs WebP %|Median ms|p95 ms|",
        "|---|---|---|---|---|---|---|---|",
    ]
    for label, z in stats.items():
        values = [
            z[k]
            for k in (
                "valid",
                "saving",
                "practical",
                "paired",
                "vs_webp",
                "median_ms",
                "p95_ms",
            )
        ]
        lines.append(
            "|"
            + label
            + "|"
            + "|".join("-" if v is None else str(round(v, 2)) for v in values)
            + "|"
        )
    (run / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    charts = run / "charts"
    charts.mkdir(exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(run.resolve() / ".mpl"))
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    categories = sorted({x["category"] for x in data})
    for mode in ("visual", "lossless"):
        fig, axes = plt.subplots(
            len(categories),
            1,
            figsize=(9, 3 * len(categories)),
            squeeze=False,
            layout="constrained",
        )
        for ax, cat in zip(axes[:, 0], categories, strict=True):
            for codec in state["backends"]:
                pts = [
                    p
                    for x in data
                    if x["category"] == cat
                    for p in x["profiles"]
                    if p["codec"] == codec and p["id"] in x[mode + "_pareto"]
                ]
                if pts:
                    ax.scatter(
                        [p["bytes"] for p in pts],
                        [
                            p["ssim"] if mode == "visual" else int(p["passed"])
                            for p in pts
                        ],
                        s=14,
                        label=codec,
                    )
            ax.set(
                title=cat,
                xlabel="Bytes",
                ylabel="SSIM" if mode == "visual" else "Exact match",
            )
            if ax.has_data():
                ax.legend()
        fig.savefig(charts / (mode + "-pareto.png"))
        plt.close(fig)
        counts = Counter(
            x[mode + "_best"]["codec"] for x in data if mode + "_best" in x
        )
        fig, ax = plt.subplots()
        ax.bar(list(counts), list(counts.values()))
        ax.set(title=mode, ylabel="Smallest verified outputs")
        fig.savefig(charts / (mode + "-winners.png"))
        plt.close(fig)
