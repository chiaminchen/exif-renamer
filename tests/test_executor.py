import csv
import os
from datetime import datetime

import pytest

from exif_renamer import executor
from exif_renamer.executor import RenameLog, RenameLogError, execute_renames
from exif_renamer.planner import PlannedOperation

NOW = datetime(2026, 12, 6, 9, 5, 7)
T = datetime(2026, 5, 3, 14, 30, 25)


def write(directory, **files):
    for name, content in files.items():
        (directory / name).write_text(content)


def contents(directory):
    """Exact on-disk names (os.listdir keeps case) mapped to file contents."""
    return {name: (directory / name).read_text() for name in sorted(os.listdir(directory))}


def op(directory, source, target, operation="rename"):
    return PlannedOperation(operation, directory / source, directory / target, T, 0)


@pytest.fixture
def media(tmp_path):
    directory = tmp_path / "media"
    directory.mkdir()
    return directory


@pytest.fixture
def log(tmp_path):
    rename_log = RenameLog.create(tmp_path / "logs", NOW)
    yield rename_log
    rename_log.close()


def log_rows(rename_log):
    rename_log.close()
    with rename_log.path.open(newline="", encoding="utf-8") as handle:
        return list(csv.reader(handle))


# --- rename log ---


def test_log_has_header_and_round_trips_rows(tmp_path):
    rename_log = RenameLog.create(tmp_path / "new" / "logs", NOW)
    source, target = tmp_path / "a, b.jpg", tmp_path / "2026.jpg"
    rename_log.append("rename", source, target)

    assert rename_log.path == tmp_path / "new" / "logs" / "20261206-090507.csv"
    assert log_rows(rename_log) == [
        ["operation", "source", "target"],
        ["rename", str(source), str(target)],
    ]


def test_log_dir_that_is_a_file_raises(tmp_path):
    (tmp_path / "logs").write_text("not a dir")

    with pytest.raises(RenameLogError):
        RenameLog.create(tmp_path / "logs", NOW)


def test_existing_log_is_never_overwritten(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    existing = logs / "20261206-090507.csv"
    existing.write_text("keep me")

    with pytest.raises(RenameLogError):
        RenameLog.create(logs, NOW)
    assert existing.read_text() == "keep me"


# --- executor ---


def test_simple_rename_is_logged(media, log):
    write(media, **{"IMG_1.HEIC": "one"})

    result = execute_renames([op(media, "IMG_1.HEIC", "new.heic")], log)

    assert contents(media) == {"new.heic": "one"}
    assert result.errors == ()
    assert log_rows(log)[1:] == [["rename", str(media / "IMG_1.HEIC"), str(media / "new.heic")]]


def test_log_failure_after_rename_keeps_file_and_reports_error(media, log, monkeypatch):
    write(media, **{"IMG_1.HEIC": "one", "IMG_2.HEIC": "two"})
    real_write = RenameLog._write
    calls = []

    def fail_first_append(self, row):
        calls.append(row)
        if len(calls) == 1:
            raise OSError("disk full")
        real_write(self, row)

    monkeypatch.setattr(RenameLog, "_write", fail_first_append)
    first = op(media, "IMG_1.HEIC", "a.heic")
    second = op(media, "IMG_2.HEIC", "b.heic")

    result = execute_renames([first, second], log)

    assert contents(media) == {"a.heic": "one", "b.heic": "two"}
    assert result.renamed == (first, second)
    assert len(result.errors) == 1
    error = result.errors[0]
    assert (error.source, error.target) == (first.source, first.target)
    assert "renamed, but not logged" in error.message and "disk full" in error.message
    assert log_rows(log)[1:] == [["rename", str(second.source), str(second.target)]]


def test_unchanged_operations_are_ignored(media, log):
    write(media, **{"same.jpg": "x"})

    result = execute_renames([op(media, "same.jpg", "same.jpg", "unchanged")], log)

    assert result == executor.ExecutionResult((), ())
    assert contents(media) == {"same.jpg": "x"}


def test_swap_uses_temporary_names(media, log):
    write(media, **{"a.jpg": "A", "b.jpg": "B"})

    result = execute_renames([op(media, "a.jpg", "b.jpg"), op(media, "b.jpg", "a.jpg")], log)

    assert contents(media) == {"a.jpg": "B", "b.jpg": "A"}
    assert result.errors == ()
    assert len(log_rows(log)) == 3


def test_chain_renames_in_dependency_order(media, log):
    write(media, **{"a.jpg": "A", "b.jpg": "B"})

    result = execute_renames([op(media, "a.jpg", "b.jpg"), op(media, "b.jpg", "c.jpg")], log)

    assert contents(media) == {"b.jpg": "A", "c.jpg": "B"}
    assert result.errors == ()


def test_case_only_rename(media, log):
    write(media, **{"IMG.JPG": "x"})

    result = execute_renames([op(media, "IMG.JPG", "img.jpg")], log)

    assert contents(media) == {"img.jpg": "x"}
    assert result.errors == ()
    assert log_rows(log)[1:] == [["rename", str(media / "IMG.JPG"), str(media / "img.jpg")]]


def test_foreign_file_at_target_is_never_overwritten(media, log):
    write(media, **{"a.jpg": "A", "taken.jpg": "foreign"})

    result = execute_renames([op(media, "a.jpg", "taken.jpg")], log)

    assert contents(media) == {"a.jpg": "A", "taken.jpg": "foreign"}
    assert [e.message for e in result.errors] == ["target exists"]
    assert log_rows(log)[1:] == []


def test_vanished_source_is_an_error(media, log):
    result = execute_renames([op(media, "gone.jpg", "new.jpg")], log)

    assert result.renamed == ()
    assert result.errors[0].message == "source is missing or not a regular file"
    assert contents(media) == {}


def test_symlink_source_is_not_renamed(media, log):
    write(media, **{"real.jpg": "x"})
    (media / "link.jpg").symlink_to(media / "real.jpg")

    result = execute_renames([op(media, "link.jpg", "new.jpg")], log)

    assert len(result.errors) == 1
    assert sorted(os.listdir(media)) == ["link.jpg", "real.jpg"]


def test_failure_after_staging_restores_original_name(media, log, monkeypatch):
    write(media, **{"a.jpg": "A", "b.jpg": "B"})
    real_rename = os.rename

    def failing_rename(src, dst):
        if os.path.basename(src).startswith(executor.TEMP_PREFIX) and os.path.basename(dst) == "b.jpg":
            raise OSError("disk unplugged")
        return real_rename(src, dst)

    monkeypatch.setattr(executor.os, "rename", failing_rename)
    result = execute_renames([op(media, "a.jpg", "b.jpg"), op(media, "b.jpg", "c.jpg")], log)

    assert contents(media) == {"a.jpg": "A", "c.jpg": "B"}
    assert [e.source.name for e in result.errors] == ["a.jpg"]
    assert "disk unplugged" in result.errors[0].message
    assert log_rows(log)[1:] == [["rename", str(media / "b.jpg"), str(media / "c.jpg")]]


def test_blocked_chain_restores_staged_file(media, log):
    write(media, **{"a.jpg": "A", "b.jpg": "B", "c.jpg": "foreign"})

    result = execute_renames([op(media, "a.jpg", "b.jpg"), op(media, "b.jpg", "c.jpg")], log)

    assert contents(media) == {"a.jpg": "A", "b.jpg": "B", "c.jpg": "foreign"}
    assert sorted(e.source.name for e in result.errors) == ["a.jpg", "b.jpg"]
    assert all("left at" not in e.message for e in result.errors)


def test_blocked_middle_of_chain_never_strands_a_staged_file(media, log, monkeypatch):
    write(media, **{"a.jpg": "A", "b.jpg": "B", "c.jpg": "C"})
    real_rename = os.rename

    def locked_b(src, dst):
        if os.path.basename(src) == "b.jpg":
            raise OSError("Operation not permitted")
        return real_rename(src, dst)

    monkeypatch.setattr(executor.os, "rename", locked_b)
    result = execute_renames(
        [op(media, "c.jpg", "a.jpg"), op(media, "a.jpg", "b.jpg"), op(media, "b.jpg", "d.jpg")],
        log,
    )

    assert contents(media) == {"a.jpg": "A", "b.jpg": "B", "c.jpg": "C"}
    assert sorted(e.source.name for e in result.errors) == ["a.jpg", "b.jpg", "c.jpg"]
    assert all("left at" not in e.message for e in result.errors)
    assert log_rows(log)[1:] == []


def test_unrestorable_staged_file_reports_its_location(media, log, monkeypatch):
    write(media, **{"a.jpg": "A", "b.jpg": "B"})
    real_rename = os.rename

    def failing_rename(src, dst):
        if os.path.basename(src).startswith(executor.TEMP_PREFIX):
            raise OSError("read-only")
        return real_rename(src, dst)

    monkeypatch.setattr(executor.os, "rename", failing_rename)
    result = execute_renames([op(media, "a.jpg", "b.jpg"), op(media, "b.jpg", "a.jpg")], log)

    assert len(result.errors) == 2
    assert all("file left at" in e.message and executor.TEMP_PREFIX in e.message for e in result.errors)
    assert sorted(contents(media).values()) == ["A", "B"]
