import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image
from src.batch import plan_batch
from src.cli import main

from src import batch

ENTRY_POINT = Path(__file__).resolve().parents[1] / "main.py"


def _run(source: Path, output: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-B",
            str(ENTRY_POINT),
            "-i",
            str(source),
            "-o",
            str(output),
            *args,
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_preview_matches_real_batch(tmp_path: Path) -> None:
    source = tmp_path / "raw"
    (source / "album").mkdir(parents=True)
    output = tmp_path / "new" / "output"
    for name in ("album/view.JPG", "image.png"):
        Image.new("RGB", (11, 7), "blue").save(source / name)
    before = {path: path.stat().st_mtime_ns for path in tmp_path.rglob("*")}
    plan = plan_batch(source, output)
    preview = _run(source, output, "--dry-run")
    assert preview.returncode == 0, preview.stderr
    expected = [
        f"[PLANNED] {job.source.relative_to(source).as_posix()} -> "
        f"{job.destination.relative_to(output).as_posix()}"
        for job in plan.jobs
    ]
    assert preview.stdout.splitlines() == expected + [
        "Planned: 2 | Skipped: 0 | Conflicts: 0"
    ]
    assert {path: path.stat().st_mtime_ns for path in tmp_path.rglob("*")} == before

    result = _run(source, output, "--workers", "2")
    assert result.returncode == 0, result.stderr
    assert set(output.rglob("*.webp")) == {job.destination for job in plan.jobs}
    for job in plan.jobs:
        with Image.open(job.destination) as image:
            assert image.format == "WEBP"
            assert image.size == (11, 7)


@pytest.mark.parametrize(
    "policy, label, code",
    [("replace", "PLANNED", 0), ("skip", "SKIPPED", 0), ("error", "CONFLICT", 1)],
)
def test_existing_policy(tmp_path: Path, policy: str, label: str, code: int) -> None:
    source = tmp_path / "raw"
    source.mkdir()
    Image.new("RGB", (12, 8)).save(source / "a.jpg")
    output = tmp_path / "out"
    output.mkdir()
    target = output / "a.webp"
    target.write_bytes(b"previous")
    old_time = target.stat().st_mtime_ns
    args = ("--existing", policy)
    preview = _run(source, output, "--dry-run", *args)
    assert preview.returncode == code, preview.stderr
    assert f"[{label}] a.jpg -> a.webp" in preview.stdout
    assert (target.read_bytes(), target.stat().st_mtime_ns) == (b"previous", old_time)

    result = _run(source, output, *args)
    assert result.returncode == code, result.stderr
    if policy == "replace":
        with Image.open(target) as image:
            assert image.format == "WEBP"
        assert "Succeeded: 1" in result.stdout
    else:
        assert (target.read_bytes(), target.stat().st_mtime_ns) == (
            b"previous",
            old_time,
        )
        assert "Savings: 0.000 MB (0.00%)" in result.stdout
        if policy == "skip":
            assert "Succeeded: 0 | Failed: 0 | Skipped: 1" in result.stdout
        else:
            assert "target already exists (--existing error)" in result.stderr
            assert "Failed: 1" in result.stdout


@pytest.mark.parametrize("dry_run", [True, False])
def test_skip_does_not_hide_collisions(tmp_path: Path, dry_run: bool) -> None:
    output = tmp_path / "output"
    output.mkdir()
    target = output / "foto.webp"
    target.write_bytes(b"original")
    for name in ("foto.jpg", "foto.png"):
        (tmp_path / name).touch()
    args = ["--existing", "skip"]
    if dry_run:
        args.append("--dry-run")
    result = _run(tmp_path, output, *args)
    assert result.returncode == 1
    assert target.read_bytes() == b"original"
    if dry_run:
        assert result.stdout.count("[CONFLICT]") == 2
        assert "Planned: 0 | Skipped: 0 | Conflicts: 2" in result.stdout
    else:
        assert "Failed: 2 | Skipped: 0" in result.stdout


def test_preview_never_executes_or_writes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "output"
    for index in range(52):
        (tmp_path / f"{index:02}.png").touch()
    with (
        patch.object(batch, "ProcessPoolExecutor") as pool,
        patch.object(Path, "mkdir") as mkdir,
    ):
        assert main(["-i", str(tmp_path), "-o", str(output), "--dry-run"]) == 0
        pool.assert_not_called()
        mkdir.assert_not_called()
    text = capsys.readouterr().out
    assert text.count("[PLANNED]") == 50
    assert "49.png -> 49.webp" in text
    assert "50.png" not in text
    assert "2 more items hidden" in text
    assert "Planned: 52 | Skipped: 0 | Conflicts: 0" in text
    assert not output.exists()


def test_mixed_batch_continues_after_decode_error(tmp_path: Path) -> None:
    folder = tmp_path / "album"
    folder.mkdir()
    (folder / "broken.jpg").touch()
    Image.new("RGB", (20, 10)).save(folder / "valid.bmp")
    checksums = {path: sha256(path.read_bytes()).digest() for path in folder.iterdir()}
    output = tmp_path / "output"
    preview = _run(tmp_path, output, "--dry-run")
    assert preview.returncode == 0
    assert "Planned: 2" in preview.stdout

    result = _run(tmp_path, output, "--workers", "2")
    assert result.returncode == 1
    assert "Succeeded: 1 | Failed: 1 | Skipped: 0" in result.stdout
    assert "broken.jpg" in result.stderr
    assert (output / "album" / "valid.webp").is_file()
    assert not (output / "album" / "broken.webp").exists()
    assert {
        path: sha256(path.read_bytes()).digest() for path in folder.iterdir()
    } == checksums


def test_slice_version() -> None:
    result = subprocess.run(
        [sys.executable, "-B", str(ENTRY_POINT), "--version"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert result.stdout.strip() == "Chop (Slice 2.0-beta.1)"


def test_legacy_defaults_and_explicit_full_size(tmp_path: Path) -> None:
    source = tmp_path / "wide.png"
    Image.linear_gradient("L").convert("RGB").resize((2400, 240)).save(source)
    checksum = sha256(source.read_bytes()).digest()
    for name, args, size in (
        ("default", [], (1920, 192)),
        ("original", ["--max-width", "16383"], (2400, 240)),
    ):
        output = tmp_path / name
        result = _run(tmp_path, output, *args)
        assert result.returncode == 0, result.stderr
        with Image.open(output / "wide.webp") as encoded:
            assert encoded.size == size
        assert sha256(source.read_bytes()).digest() == checksum


@pytest.mark.parametrize("mode", [[], ["--dry-run"]])
def test_empty_input_and_scan_failure(tmp_path: Path, mode: list[str]) -> None:
    args = ["-i", str(tmp_path), "-o", str(tmp_path / "out"), *mode]
    with patch.object(batch, "ProcessPoolExecutor") as pool:
        assert main(args) == 0
        pool.assert_not_called()
    with patch.object(Path, "iterdir", side_effect=PermissionError("cannot scan")):
        assert main(args) == 1


@pytest.mark.parametrize("mode", [[], ["--dry-run"]])
def test_invalid_arguments(tmp_path: Path, mode: list[str]) -> None:
    for args in (
        ["--existing", "ignore"],
        ["--input", str(tmp_path / "missing")],
        ["--output", str(tmp_path)],
        ["--workers", "0"],
        ["--quality", "101"],
    ):
        with pytest.raises(SystemExit) as error:
            main(["-i", str(tmp_path), "-o", str(tmp_path / "out"), *mode, *args])
        assert error.value.code == 2
