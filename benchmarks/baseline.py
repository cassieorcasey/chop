"""Exercise the production CLI and record output sizes, dimensions and source hashes."""

import argparse
import csv
import hashlib
import subprocess
import sys
from pathlib import Path
from time import perf_counter

from PIL import Image

ENTRY = Path(__file__).resolve().parents[1] / "main.py"


def run(source: Path, output: Path) -> None:
    output.mkdir(parents=True)
    files = sorted(source.glob("*/*.*"))
    hashes = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    with (output / "baseline.csv").open("x", encoding="utf8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("mode", "trial", "exit", "batch_s", "file", "sha256", "input_bytes",
                         "width", "height", "output_bytes", "out_width", "out_height", "icc_kept"))
        for label, options in (("default", []), ("original", ["--max-width", "16383"])):
            dest = output / label
            command = [sys.executable, str(ENTRY), "-i", str(source), "-o", str(dest),
                       "--workers", "2", *options]
            for trial in range(4):
                start = perf_counter()
                result = subprocess.run(command, capture_output=True, text=True)
                duration = perf_counter() - start
                if result.returncode:
                    raise RuntimeError(f"exit {result.returncode}: {result.stderr}")
                for path in files:
                    if hashlib.sha256(path.read_bytes()).hexdigest() != hashes[path]:
                        raise ValueError(f"source changed: {path}")
                    relative = path.relative_to(source)
                    target = (dest / relative).with_suffix(".webp")
                    with Image.open(path) as original, Image.open(target) as encoded:
                        if trial:
                            writer.writerow((label, trial, result.returncode, duration,
                                             relative.as_posix(), hashes[path], path.stat().st_size,
                                             *original.size, target.stat().st_size, *encoded.size,
                                             original.info.get("icc_profile") == encoded.info.get("icc_profile")))
                print(label, trial, result.returncode, round(duration, 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.source, args.output)
