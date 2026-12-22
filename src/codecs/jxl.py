"""Optional libjxl command-line transport for static images."""

import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from ..encoder import ReferenceImage
from .base import (
    CandidateConfig,
    DecodedCandidate,
    JxlConfig,
    PngConfig,
    RegisteredCodec,
)
from .png import PNG


def binary(name: str) -> str | None:
    custom = os.getenv("CHOP_" + name.upper())
    if custom and not Path(custom).is_absolute():
        return None
    found = shutil.which(custom or name)
    if found and os.name == "nt" and Path(found).suffix.lower() != ".exe":
        return None
    return found


def invoke(name: str, args: list[str], log: list[dict]) -> str:
    exe = binary(name)
    if not exe:
        raise OSError("codec_unavailable")
    start = perf_counter()
    item = {"tool": name, "threads": 1, "exit_code": None, "timeout": False}
    log.append(item)
    try:
        result = subprocess.run(
            [exe, *args], capture_output=True, timeout=120, check=False, shell=False
        )
        item["exit_code"] = result.returncode
        if result.returncode:
            raise OSError("libjxl failed")
        return (result.stdout + result.stderr).decode(errors="replace").strip()
    except subprocess.TimeoutExpired as exc:
        item["timeout"] = True
        raise TimeoutError(
            "encode_timeout" if name == "cjxl" else "decode_timeout"
        ) from exc
    finally:
        item["elapsed_ms"] = (perf_counter() - start) * 1000


class JXL(RegisteredCodec):
    format_id = "jxl"
    extension = ".jxl"

    def __init__(self) -> None:
        self.log: list[dict] = []

    def encode(self, ref: ReferenceImage, config: CandidateConfig, dest: Path) -> int:
        self.log.clear()
        if dest.exists():
            raise FileExistsError(dest)
        p = config.params
        if not isinstance(p, JxlConfig):
            raise ValueError("codec_incompatible")
        with TemporaryDirectory(dir=dest.parent) as tmp:
            source = Path(tmp) / "reference.png"
            n = PNG().encode(
                ref, CandidateConfig("png", "lossless", PngConfig()), source
            )
            invoke(
                "cjxl",
                [
                    str(source),
                    str(dest),
                    "--distance",
                    str(p.distance),
                    "--effort",
                    str(p.effort),
                    "--num_threads=1",
                ],
                self.log,
            )
            self.log[-1]["staging_bytes"] = n
        return dest.stat().st_size

    def decode(self, path: Path) -> DecodedCandidate:
        with path.open("rb") as f:
            if not f.read(12).startswith((b"\xff\x0a", b"\0\0\0\x0cJXL \r\n\x87\n")):
                raise ValueError("format_mismatch")
        with TemporaryDirectory(dir=path.parent) as tmp:
            decoded = Path(tmp) / "decoded.png"
            invoke("djxl", [str(path), str(decoded), "--num_threads=1"], self.log)
            self.log[-1]["staging_bytes"] = decoded.stat().st_size
            return DecodedCandidate(PNG().decode(decoded).raster, "jxl")
