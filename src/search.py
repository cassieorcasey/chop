"""Bounded candidate pools and optional feature-based ranking."""

import json
from dataclasses import asdict
from itertools import product, zip_longest
from pathlib import Path

import numpy as np
from PIL import Image

from .codecs.base import (
    AvifConfig,
    CandidateConfig,
    JpegConfig,
    JxlConfig,
    Params,
    PngConfig,
    WebPConfig,
)
from .encoder import ReferenceImage

BUDGET = {"fast": 6, "balanced": 12, "max": 36}
PROFILE = json.loads(
    Path(__file__).with_name("search-profile.json").read_text(encoding="utf8")
)


def describe(ref: ReferenceImage) -> dict:
    im = ref.raster
    thumb = im.copy()
    thumb.thumbnail((256, 256), Image.Resampling.LANCZOS)
    rgb = thumb.convert("RGB")
    gray = np.asarray(rgb.convert("L"), dtype=np.float32)
    delta = np.maximum(
        np.abs(np.diff(gray, axis=1, prepend=gray[:, :1])),
        np.abs(np.diff(gray, axis=0, prepend=gray[:1])),
    )
    colors = len(rgb.getcolors(65536) or [])
    edges = float(np.mean(delta > 25))
    smooth = float(np.mean(delta < 3))
    group = (
        "graphic-like"
        if colors <= 256 or smooth > 0.78 and edges > 0.04
        else "smooth-gradient"
        if smooth > 0.72 and edges < 0.02
        else "photo-like"
        if colors > 4096 and smooth < 0.5
        else "mixed"
    )
    alpha = np.asarray(thumb.convert("RGBA"))[:, :, 3]
    pixels = im.width * im.height
    return dict(
        group=group,
        width=im.width,
        height=im.height,
        aspect=im.width / im.height,
        megapixels=pixels / 1e6,
        bpp=ref.input_bytes * 8 / pixels,
        source_format=ref.path.suffix.lower(),
        colors=colors,
        entropy=rgb.convert("L").entropy(),
        edge_density=edges,
        variation=float(delta.std()),
        smooth=smooth,
        alpha_coverage=float(np.mean(alpha < 255)),
        alpha_variation=float(alpha.std()),
    )


def pool(name: str, mode: str) -> list[CandidateConfig]:
    params: list[Params]
    if name == "webp":
        params = [
            WebPConfig(True, q, m)
            for q, m in [
                (50, 4),
                (80, 4),
                (100, 6),
                (50, 0),
                (80, 6),
                (100, 4),
                (80, 0),
                (100, 0),
                (50, 6),
            ]
        ]
        if mode == "visual":
            params[1:1] = [
                WebPConfig(False, q, m)
                for m, q in product(
                    (4, 6, 0), (90, 80, 95, 85, 70, 100, 55, 65, 75, 45)
                )
            ]
    elif name == "jpeg":
        params = [
            JpegConfig(q, s) for s, q in product(("4:4:4", "4:2:0"), (90, 95, 85, 80))
        ]
    elif name == "png":
        params = [PngConfig(), PngConfig(9, True), PngConfig(9), PngConfig(3)]
    elif name == "avif":
        params = [
            AvifConfig(q, v, s)
            for v, s, q in product((6, 4), ("4:4:4", "4:2:0"), (90, 95, 80, 70, 60))
        ]
    elif name == "jxl":
        params = [
            JxlConfig(d, e) for e, d in product((5, 3, 7), (0, 1, 0.5, 1.5, 2, 3))
        ]
    else:
        raise ValueError("unknown format")
    out = []
    for p in params:
        exact = (
            isinstance(p, PngConfig)
            or isinstance(p, WebPConfig)
            and p.lossless
            or isinstance(p, JxlConfig)
            and p.distance == 0
        )
        if exact or mode == "visual":
            out.append(CandidateConfig(name, "lossless" if exact else "visual", p))
    return out


def signature(c: CandidateConfig) -> str:
    return c.format_id + ":" + json.dumps(asdict(c.params), sort_keys=True)


def candidates(
    names: tuple[str, ...], mode: str, effort: str, auto: bool
) -> tuple[list[CandidateConfig], int]:
    groups = [pool(n, mode) for n in names]
    if not auto:
        items = groups[0]
        limit = {"fast": 1, "balanced": 3, "max": len(items)}[effort]
        return items[:limit], min(limit, len(items))
    priority = PROFILE["priority"]
    for group in groups:
        group.sort(key=lambda c: priority.get(signature(c), 0), reverse=True)
        if group and group[0].format_id == "webp" and mode == "visual":
            first = next(c for c in group if not c.lossless)
            group.remove(first)
            group.insert(0, first)
    ordered = [p for row in zip_longest(*groups) for p in row if p]
    fallback = next((p for p in ordered if p.lossless), None)
    if fallback and ordered.index(fallback) >= len(groups):
        ordered.remove(fallback)
        ordered.insert(len(groups), fallback)
    return list(dict.fromkeys(ordered))[: BUDGET[effort]], BUDGET[effort]


def rank(items: list[CandidateConfig], features: dict) -> list[CandidateConfig]:
    scores = PROFILE["groups"].get(features["group"], PROFILE["priority"])

    def weight(c: CandidateConfig) -> float:
        bonus = (
            0.15
            if c.lossless
            and (features["alpha_coverage"] or features["group"] == "graphic-like")
            else 0
        )
        return scores.get(signature(c), 0) + bonus

    ordered = sorted(items, key=weight, reverse=True)
    representatives = {}
    for c in ordered:
        representatives.setdefault(c.format_id, c)
    # Preserve diversity even when one codec dominates the provisional scores.
    first = list(representatives.values())
    for exact in (False, True):
        sample = next(
            (c for c in ordered if c.format_id == "webp" and c.lossless == exact), None
        )
        if sample and sample not in first:
            first.append(sample)
    return first + [c for c in ordered if c not in first]
