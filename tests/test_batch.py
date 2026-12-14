from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from src import batch
from src.batch import ExistingPolicy, ImageJob, PlannedItem, plan_batch, run_batch
from src.processor import ProcessingOptions, ProcessingResult, process_image


def test_plan_is_ordered_read_only_and_excludes_nested_output(tmp_path: Path) -> None:
    output = tmp_path / "inner" / "out"
    output.mkdir(parents=True)
    (output / "ignore.png").touch()
    for name in ("z.JPG", "inner/y.JPEG", "inner.bmp", "A.PNG", "ignore.gif", "ignore.webp"):
        (tmp_path / name).touch()

    with (
        patch.object(batch, "ProcessPoolExecutor") as pool,
        patch.object(batch, "process_image") as encode,
    ):
        plan = plan_batch(tmp_path, output)
        assert plan == plan_batch(tmp_path, output)
        pool.assert_not_called()
        encode.assert_not_called()

    assert [job.source.relative_to(tmp_path).as_posix() for job in plan.jobs] == [
        "A.PNG", "inner.bmp", "inner/y.JPEG", "z.JPG"
    ]
    assert plan.planned_count == 4
    assert list(output.iterdir()) == [output / "ignore.png"]


@pytest.mark.parametrize("policy", ["replace", "skip", "error"])
def test_collisions_precede_existing_policy(tmp_path: Path, policy: ExistingPolicy) -> None:
    source = tmp_path / "input"
    output = tmp_path / "output"
    (source / "group.webp").mkdir(parents=True)
    output.mkdir()
    (output / "foto.webp").write_bytes(b"old")
    for name in ("foto.jpg", "FOTO.png", "Group.bmp", "group.webp/nested.png"):
        (source / name).touch()

    plan = plan_batch(source, output, policy)
    assert plan.conflict_count == 4
    assert plan.jobs == ()
    assert all(item.reason == "source filename collision on target .webp" for item in plan.items)
    with patch.object(batch, "ProcessPoolExecutor") as pool:
        report = run_batch(source, output, ProcessingOptions(), 2, policy)
        pool.assert_not_called()
    assert report.conflicts == plan.items
    assert len(report.failures) == 4
    assert not report.skipped
    assert (output / "foto.webp").read_bytes() == b"old"


@pytest.mark.parametrize("policy", ["replace", "skip", "error"])
def test_directory_target_always_conflicts(tmp_path: Path, policy: ExistingPolicy) -> None:
    source = tmp_path / "photo.png"
    source.touch()
    target = tmp_path / "output" / "photo.webp"
    target.mkdir(parents=True)
    plan = plan_batch(tmp_path, target.parent, policy)
    assert plan.items == (
        PlannedItem(source, target, "conflict", "target path is an existing directory"),
    )


@pytest.mark.parametrize("policy", ["skip", "error"])
def test_existing_targets_never_start_workers(tmp_path: Path, policy: ExistingPolicy) -> None:
    output = tmp_path / "output"
    output.mkdir()
    (tmp_path / "photo.jpg").touch()
    (output / "photo.webp").touch()
    with patch.object(batch, "ProcessPoolExecutor") as pool:
        report = run_batch(tmp_path, output, ProcessingOptions(), 1, policy)
        pool.assert_not_called()
    assert not report.successes
    assert len(report.skipped) == int(policy == "skip")
    assert len(report.failures) == int(policy == "error")


@pytest.mark.parametrize("policy", ["skip", "error"])
def test_only_successes_contribute_bytes(tmp_path: Path, policy: ExistingPolicy) -> None:
    output = tmp_path / "output"
    output.mkdir()
    (tmp_path / "old.jpg").write_bytes(b"invalid source")
    (output / "old.webp").write_bytes(b"x" * 4000)
    source = tmp_path / "new.bmp"
    Image.new("RGB", (32, 16), "red").save(source)
    report = run_batch(tmp_path, output, ProcessingOptions(), 1, policy)

    assert len(report.successes) == 1
    assert report.successes[0].destination == output / "new.webp"
    assert len(report.skipped) == int(policy == "skip")
    assert len(report.conflicts) == len(report.failures) == int(policy == "error")
    assert report.input_bytes == source.stat().st_size
    assert report.output_bytes == (output / "new.webp").stat().st_size
    assert report.saved_percent == pytest.approx(100 * (1 - report.output_bytes / report.input_bytes))


@pytest.mark.parametrize("policy, status", [("skip", "skipped"), ("error", "conflict")])
def test_target_created_during_encoding_is_preserved(
    tmp_path: Path, policy: ExistingPolicy, status: str
) -> None:
    source = tmp_path / "race.png"
    target = tmp_path / "race.webp"
    Image.new("RGB", (10, 10)).save(source)

    def concurrent_writer(src: Path, dest: Path, options: ProcessingOptions) -> ProcessingResult:
        result = process_image(src, dest, options)
        target.write_bytes(b"other process")
        return result

    with patch.object(batch, "process_image", side_effect=concurrent_writer):
        result = batch._run_job(ImageJob(source, target), ProcessingOptions(), policy)
    assert isinstance(result, PlannedItem)
    assert result.status == status
    assert target.read_bytes() == b"other process"


def test_invalid_planner_paths(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        plan_batch(tmp_path, tmp_path)
    with pytest.raises(ValueError):
        plan_batch(tmp_path / "missing", tmp_path)
    file = tmp_path / "file"
    file.touch()
    with pytest.raises(ValueError):
        plan_batch(file, tmp_path)
