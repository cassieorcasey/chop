"""Aggregate paired samples without counting repetitions as separate images."""

import argparse
import csv
import json
import os
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from .run import Row, save


def stats(images: list[Row], mode: str) -> Row:
    valid = [x for x in images if x.get(mode)]
    pairs = [x for x in valid if x.get("legacy")]
    source = sum(x["input_bytes"] for x in valid)
    total = sum(x[mode]["bytes"] for x in valid)
    base = sum(x["legacy"]["bytes"] for x in pairs)
    times = [x[mode]["encode_ms"] for x in valid]
    return dict(
        n=len(images),
        valid=len(valid),
        coverage=len(valid) / len(images),
        smaller=sum(x[mode]["bytes"] < x["input_bytes"] for x in valid) / len(images),
        saving=100 * (1 - total / source) if source else None,
        practical=(
            100
            * (1 - sum(min(x["input_bytes"], x[mode]["bytes"]) for x in valid) / source)
            if source
            else None
        ),
        paired=len(pairs),
        vs_legacy=(
            100 * (1 - sum(x[mode]["bytes"] for x in pairs) / base) if base else None
        ),
        median_ms=statistics.median(times) if times else None,
        p95_ms=float(np.percentile(times, 95)) if times else None,
    )


def summarize(run: Path) -> None:
    state = json.loads((run / "run.json").read_bytes())
    with (run / "candidates.csv").open(encoding="utf8") as f:
        rows = list(csv.DictReader(f))
    if state["schema_version"] == 2:
        from .comparison import compare

        return compare(run, state, rows)
    groups = defaultdict(list)
    for r in rows:
        groups[r["image_id"], r["candidate_id"]].append(r)
    images = {
        i: dict(image_id=i, category="error", format="unknown", profiles=[])
        for i in state["source_hashes"]
    }
    for (i, key), batch in sorted(groups.items()):
        r = batch[0]
        x = images[i]
        x.update(
            category=r["category"],
            format=r["format"],
            input_bytes=int(r["input_bytes"]),
        )
        if (
            len(batch) != (1 if state["smoke"] else state["config"]["repetitions"])
            or len({(s["output_bytes"], s["reason_code"]) for s in batch}) != 1
            or r["status"] in ("error", "not_applicable")
        ):
            continue
        n = int(r["output_bytes"])
        profile = dict(
            id=key,
            bytes=n,
            saving=100 * (1 - n / x["input_bytes"]),
            ratio=x["input_bytes"] / n,
            passed=r["status"] == "passed",
            ssim=float(r["ssim"]) if r["ssim"] else None,
            **{
                k: statistics.median(float(s[k]) for s in batch)
                for k in ("encode_ms", "decode_ms", "evaluation_ms")
            },
        )
        x["profiles"].append(profile)
        mode = key.split("-")[0]
        if profile["passed"] and (mode not in x or n < x[mode]["bytes"]):
            x[mode] = profile
    data = list(images.values())
    for x in data:
        valid = {p["id"]: p for p in x["profiles"] if p["passed"]}
        balanced = [
            valid[f"lossy-{q}-4"]
            for q in (55, 70, 80, 85, 90)
            if f"lossy-{q}-4" in valid
        ]
        if balanced:
            x["balanced"] = min(balanced, key=lambda p: p["bytes"])
        elif "lossless-50-4" in valid:
            x["balanced"] = valid["lossless-50-4"]
        if "lossy-90-4" in valid:
            x["fixed"] = valid["lossy-90-4"]
    paired = [x for x in data if "fixed" in x and "balanced" in x]
    baseline = sum(x["fixed"]["bytes"] for x in paired)
    saving = (
        100 * (1 - sum(x["balanced"]["bytes"] for x in paired) / baseline)
        if baseline
        else None
    )
    review = []
    for x in data:
        visual = [
            p
            for p in x["profiles"]
            if p["id"].startswith("lossy") and p["ssim"] is not None
        ]
        front = [
            p
            for p in visual
            if not any(
                q["bytes"] <= p["bytes"]
                and q["ssim"] >= p["ssim"]
                and (q["bytes"], q["ssim"]) != (p["bytes"], p["ssim"])
                for q in visual
            )
        ]
        x["pareto"] = [p["id"] for p in front]
        failed = [p for p in visual if not p["passed"]]
        for key in sorted(
            {
                p["id"]
                for p in [
                    x.get("lossy"),
                    max(failed, key=lambda p: p["ssim"], default=None),
                    max(visual, key=lambda p: p["ssim"], default=None),
                    x.get("lossless"),
                ]
                if p
            }
        ):
            review.append((x["image_id"], key))
    path = run / "review.csv"
    if not path.exists():
        import random

        random.Random(state["config"]["seed"]).shuffle(review)
        with path.open("w", newline="", encoding="utf8") as f:
            w = csv.writer(f)
            w.writerow(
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
            for j, (i, k) in enumerate(review):
                w.writerow([f"B{j:04}", i, k, "", "", "", ""])
    with path.open(encoding="utf8") as f:
        labels = Counter(r["status"] or "pending" for r in csv.DictReader(f))
    sections = {"all": data}
    for k in ("category", "format"):
        for x in data:
            sections.setdefault(k + " " + x[k], []).append(x)
    totals = {
        s: {
            m: stats(group, m)
            for m in ("lossless", "lossy", "legacy", "fixed", "balanced")
        }
        for s, group in sections.items()
    }
    save(
        run / "results.json",
        dict(
            images=data,
            summary=totals,
            review=dict(labels),
            paired_fixed=len(paired),
            balanced_vs_fixed_pct=saving,
        ),
    )
    lines = [
        "# Slice 1.0 · " + state["split"],
        "",
        "Review " + str(dict(labels)),
        f"Offline balanced vs fixed Q90 M4 on {len(paired)} pairs: "
        f"{round(saving, 2) if saving is not None else 'unavailable'}% savings. "
        "Times below cover only the winning encode.",
        "",
        "Legacy = Q82 M6 with matched metadata. Savings in %, times in ms. "
        "Paired comparisons require both gates.",
        "",
        "|Group|Mode|Valid/N|Savings|Practical|Pairs|vs legacy|Median|p95|",
        "|---|---|---|---|---|---|---|---|---|",
    ]

    def fmt(v: float | None) -> str:
        return "-" if v is None else f"{v:.2f}"

    for group, values in totals.items():
        for mode, z in values.items():
            lines.append(
                f"|{group}|{mode}|{z['valid']}/{z['n']}|{fmt(z['saving'])}|{fmt(z['practical'])}|{z['paired']}|{fmt(z['vs_legacy'])}|{fmt(z['median_ms'])}|{fmt(z['p95_ms'])}|"
            )
    lines += ["", "## Pareto · bytes / global SSIM", ""] + [
        x["image_id"] + " — " + ", ".join(x["pareto"]) + "  " for x in data
    ]
    (run / "summary.md").write_text("\n".join(lines), encoding="utf8")
    charts = run / "charts"
    charts.mkdir(exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(run.resolve() / ".mpl"))
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    for name in ("quality", "savings", "time"):
        fig, ax = plt.subplots()
        for group, items in sections.items():
            if not group.startswith("category"):
                continue
            pts = [
                p
                for x in items
                for p in x["profiles"]
                if p["id"].startswith("lossy") and p["ssim"] is not None
            ]
            if not pts:
                continue
            if name == "savings":
                ax.hist([p["saving"] for p in pts], alpha=0.45, label=group)
            else:
                ax.scatter(
                    [p["bytes"] for p in pts],
                    [p["ssim" if name == "quality" else "encode_ms"] for p in pts],
                    s=8,
                    label=group,
                )
        ax.set(
            xlabel="Savings (%)" if name == "savings" else "WebP bytes",
            ylabel={
                "quality": "SSIM",
                "time": "Median encode (ms)",
                "savings": "Candidates",
            }[name],
        )
        if ax.has_data():
            ax.legend()
        fig.savefig(charts / (name + ".png"), bbox_inches="tight")
        plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True, type=Path)
    summarize(parser.parse_args().run)
