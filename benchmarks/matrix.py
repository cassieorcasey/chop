"""Reproducible cross-codec candidate matrix."""

from collections.abc import Iterator
from itertools import product

from src.codecs import REGISTRY
from src.codecs.base import (
    AvifConfig,
    CandidateConfig,
    JpegConfig,
    JxlConfig,
    Params,
    PngConfig,
    WebPConfig,
)


def configs(codecs: dict) -> Iterator[CandidateConfig]:
    for name, g in codecs.items():
        if name not in REGISTRY:
            raise ValueError("unknown codec")
        params: list[Params]
        if name == "webp":
            if g["grid"] != "slice-1.0":
                raise ValueError("invalid WebP grid")
            params = [
                WebPConfig(lossless, q, m)
                for lossless in (False, True)
                for q in (
                    [50, 80, 100]
                    if lossless
                    else [45, 55, 65, 70, 75, 80, 85, 90, 95, 100]
                )
                for m in [0, 4, 6]
            ]
        elif name == "jpeg":
            params = [JpegConfig(*v) for v in product(g["quality"], g["subsampling"])]
        elif name == "png":
            params = [PngConfig(c) for c in g["compress_level"]]
            if g["include_optimize"]:
                params.append(PngConfig(9, True))
        elif name == "avif":
            params = [
                AvifConfig(*v)
                for v in product(g["quality"], g["speed"], g["subsampling"])
            ]
        else:
            params = [JxlConfig(*v) for v in product(g["distance"], g["effort"])]
        if not params or len(set(params)) != len(params):
            raise ValueError("empty or duplicate profiles")
        for p in params:
            lossless = (
                isinstance(p, PngConfig)
                or isinstance(p, WebPConfig)
                and p.lossless
                or isinstance(p, JxlConfig)
                and p.distance == 0
            )
            yield CandidateConfig(name, "lossless" if lossless else "visual", p)


def matrix(cfg: dict, smoke: bool, codec: str = "all") -> dict[str, CandidateConfig]:
    groups = {}
    for candidate in configs(cfg["codecs"]):
        if codec not in ("all", candidate.format_id):
            continue
        key = f"{candidate.format_id}-{candidate.coding_mode}"
        groups.setdefault(key, []).append(candidate)
    if not groups:
        raise ValueError("codec missing from grid")
    return {
        f"{key}-{i:02}": c
        for key, items in groups.items()
        for i, c in enumerate(items)
        if not smoke or i == len(items) - 1
    }
