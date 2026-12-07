import csv
import errno
import os
import stat
from datetime import datetime
from pathlib import Path

import pytest

from exif_renamer import executor
from exif_renamer.executor import RenameLog, RenameLogError, execute_renames, execute_transfers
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


# --- transfers ---


@pytest.fixture
def dest(tmp_path):
    directory = tmp_path / "dest"
    directory.mkdir()
    return directory


def transfer(media, dest, source, target, operation="move"):
    return PlannedOperation(operation, media / source, dest / target, T, 0)


def aged(path):
    os.utime(path, ns=(1_600_000_000_000_000_000, 1_600_000_000_000_000_000))
    return os.stat(path).st_mtime_ns


def exdev_for(monkeypatch, source):
    real_rename = os.rename

    def rename(src, dst):
        if os.fspath(src) == os.fspath(source):
            raise OSError(errno.EXDEV, "Cross-device link")
        return real_rename(src, dst)

    monkeypatch.setattr(os, "rename", rename)


def test_same_device_move_is_logged(media, dest, log):
    write(media, **{"IMG_1.JPG": "one"})
    move = transfer(media, dest, "IMG_1.JPG", "a.jpg")

    result = execute_transfers([move], log)

    assert result.transferred == (move,) and result.errors == () and result.not_attempted == 0
    assert contents(media) == {}
    assert contents(dest) == {"a.jpg": "one"}
    assert log_rows(log)[1:] == [["move", str(media / "IMG_1.JPG"), str(dest / "a.jpg")]]


def test_copy_keeps_source_and_preserves_mtime(media, dest, log):
    write(media, **{"IMG_1.JPG": "one"})
    mtime = aged(media / "IMG_1.JPG")
    copy = transfer(media, dest, "IMG_1.JPG", "a.jpg", "copy")

    result = execute_transfers([copy], log)

    assert result.transferred == (copy,)
    assert contents(media) == {"IMG_1.JPG": "one"}
    assert contents(dest) == {"a.jpg": "one"}
    assert os.stat(dest / "a.jpg").st_mtime_ns == mtime
    assert log_rows(log)[1:] == [["copy", str(media / "IMG_1.JPG"), str(dest / "a.jpg")]]


def test_cross_device_move_copies_then_unlinks(media, dest, log, monkeypatch):
    write(media, **{"IMG_1.JPG": "one"})
    mtime = aged(media / "IMG_1.JPG")
    exdev_for(monkeypatch, media / "IMG_1.JPG")
    move = transfer(media, dest, "IMG_1.JPG", "a.jpg")

    result = execute_transfers([move], log)

    assert result.transferred == (move,) and result.errors == ()
    assert contents(media) == {}
    assert contents(dest) == {"a.jpg": "one"}
    assert os.stat(dest / "a.jpg").st_mtime_ns == mtime
    assert log_rows(log)[1:] == [["move", str(media / "IMG_1.JPG"), str(dest / "a.jpg")]]


def test_cross_device_move_that_cannot_unlink_source_logs_a_copy(media, dest, log, monkeypatch):
    write(media, **{"IMG_1.JPG": "one"})
    exdev_for(monkeypatch, media / "IMG_1.JPG")

    def refuse(path):
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(os, "unlink", refuse)
    move = transfer(media, dest, "IMG_1.JPG", "a.jpg")

    result = execute_transfers([move], log)

    assert result.transferred == ()
    assert [e.message for e in result.errors] == ["copied, but source not removed: [Errno 13] Permission denied"]
    assert contents(media) == {"IMG_1.JPG": "one"}
    assert contents(dest) == {"a.jpg": "one"}
    assert log_rows(log)[1:] == [["copy", str(media / "IMG_1.JPG"), str(dest / "a.jpg")]]


@pytest.mark.parametrize("operation", ["move", "copy"])
def test_transfer_never_overwrites_target(media, dest, log, operation):
    write(media, **{"IMG_1.JPG": "one"})
    write(dest, **{"a.jpg": "theirs"})

    result = execute_transfers([transfer(media, dest, "IMG_1.JPG", "a.jpg", operation)], log)

    assert [e.message for e in result.errors] == ["target exists"]
    assert contents(media) == {"IMG_1.JPG": "one"}
    assert contents(dest) == {"a.jpg": "theirs"}
    assert log_rows(log)[1:] == []


def test_target_appearing_during_copy_is_never_overwritten(media, dest, log, monkeypatch):
    write(media, **{"IMG_1.JPG": "one"})
    real_write = executor._write_synced

    def copy_then_race(reader, writer):
        real_write(reader, writer)
        write(dest, **{"a.jpg": "theirs"})

    monkeypatch.setattr(executor, "_write_synced", copy_then_race)

    result = execute_transfers([transfer(media, dest, "IMG_1.JPG", "a.jpg", "copy")], log)

    assert [e.message for e in result.errors] == ["target exists"]
    assert contents(dest) == {"a.jpg": "theirs"}


def test_symlink_or_vanished_source_is_an_error(media, dest, log):
    write(media, **{"real.jpg": "one"})
    (media / "link.jpg").symlink_to(media / "real.jpg")

    result = execute_transfers(
        [transfer(media, dest, "link.jpg", "a.jpg"), transfer(media, dest, "gone.jpg", "b.jpg")], log
    )

    assert [e.message for e in result.errors] == ["source is missing or not a regular file"] * 2
    assert contents(dest) == {}


def test_full_disk_stops_remaining_transfers(media, dest, log, monkeypatch):
    write(media, **{"IMG_1.JPG": "one", "IMG_2.JPG": "two", "IMG_3.JPG": "three"})

    def full(reader, writer):
        writer.write(b"partial")
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(executor, "_write_synced", full)
    ops = [transfer(media, dest, f"IMG_{n}.JPG", f"{n}.jpg", "copy") for n in (1, 2, 3)]

    result = execute_transfers(ops, log)

    assert result.transferred == ()
    assert [e.source.name for e in result.errors] == ["IMG_1.JPG"]
    assert result.not_attempted == 2
    assert contents(dest) == {}
    assert len(contents(media)) == 3


def test_non_fatal_error_continues_with_next_transfer(media, dest, log, monkeypatch):
    write(media, **{"IMG_1.JPG": "one", "IMG_2.JPG": "two"})
    real_rename = os.rename

    def rename(src, dst):
        if os.fspath(src).endswith("IMG_1.JPG"):
            raise PermissionError(errno.EACCES, "Permission denied")
        return real_rename(src, dst)

    monkeypatch.setattr(os, "rename", rename)
    ops = [transfer(media, dest, "IMG_1.JPG", "1.jpg"), transfer(media, dest, "IMG_2.JPG", "2.jpg")]

    result = execute_transfers(ops, log)

    assert [op.target.name for op in result.transferred] == ["2.jpg"]
    assert len(result.errors) == 1 and result.not_attempted == 0
    assert contents(dest) == {"2.jpg": "two"}


def test_rename_operations_are_not_transfers(media, dest, log):
    write(media, **{"IMG_1.JPG": "one"})

    result = execute_transfers([op(media, "IMG_1.JPG", "a.jpg")], log)

    assert result == executor.TransferResult((), (), 0)
    assert contents(media) == {"IMG_1.JPG": "one"}


@pytest.mark.parametrize("operation, done", [("move", "moved"), ("copy", "copied")])
def test_log_failure_after_transfer_keeps_file_and_reports_error(media, dest, log, monkeypatch, operation, done):
    write(media, **{"IMG_1.JPG": "one"})

    def fail(self, row):
        raise OSError("disk full")

    monkeypatch.setattr(RenameLog, "_write", fail)
    planned = transfer(media, dest, "IMG_1.JPG", "a.jpg", operation)

    result = execute_transfers([planned], log)

    assert contents(dest) == {"a.jpg": "one"}
    assert result.transferred == (planned,)
    assert len(result.errors) == 1
    assert f"{done}, but not logged" in result.errors[0].message and "disk full" in result.errors[0].message


# --- flushing ---


@pytest.fixture
def calls(monkeypatch):
    """Record syncs, renames, and unlinks in order while still performing them."""
    events = []
    real_sync, real_rename, real_unlink = executor._sync, os.rename, os.unlink

    def sync(fd):
        events.append(("sync", "dir" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file"))
        real_sync(fd)

    def rename(src, dst):
        events.append(("rename", Path(src).name, Path(dst).name))
        real_rename(src, dst)

    def unlink(path):
        events.append(("unlink", Path(path).name))
        real_unlink(path)

    monkeypatch.setattr(executor, "_sync", sync)
    monkeypatch.setattr(os, "rename", rename)
    monkeypatch.setattr(os, "unlink", unlink)
    return events


def test_copy_flushes_temp_before_rename_and_directory_after(media, dest, log, calls):
    write(media, **{"IMG_1.JPG": "one"})

    result = execute_transfers([transfer(media, dest, "IMG_1.JPG", "a.jpg", "copy")], log)

    assert result.errors == ()
    temp = calls[1][1]
    assert temp.startswith(executor.TEMP_PREFIX)
    assert calls == [("sync", "file"), ("rename", temp, "a.jpg"), ("sync", "dir")]


def test_cross_device_move_flushes_before_unlinking_source(media, dest, log, calls, monkeypatch):
    write(media, **{"IMG_1.JPG": "one"})
    rename = os.rename

    def exdev(src, dst):
        if os.fspath(src) == os.fspath(media / "IMG_1.JPG"):
            raise OSError(errno.EXDEV, "Cross-device link")
        rename(src, dst)

    monkeypatch.setattr(os, "rename", exdev)

    result = execute_transfers([transfer(media, dest, "IMG_1.JPG", "a.jpg")], log)

    assert result.errors == () and contents(media) == {}
    temp = calls[1][1]
    assert calls == [("sync", "file"), ("rename", temp, "a.jpg"), ("sync", "dir"), ("unlink", "IMG_1.JPG")]


def test_same_device_move_needs_no_flush(media, dest, log, calls):
    write(media, **{"IMG_1.JPG": "one"})

    execute_transfers([transfer(media, dest, "IMG_1.JPG", "a.jpg")], log)

    assert calls == [("rename", "IMG_1.JPG", "a.jpg")]


def test_failed_file_flush_removes_temp_and_keeps_source(media, dest, log, monkeypatch):
    write(media, **{"IMG_1.JPG": "one"})

    def fail(fd):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(executor, "_sync", fail)

    result = execute_transfers([transfer(media, dest, "IMG_1.JPG", "a.jpg", "copy")], log)

    assert [e.message for e in result.errors] == ["[Errno 5] Input/output error"]
    assert result.transferred == () and result.not_attempted == 0
    assert contents(dest) == {}
    assert contents(media) == {"IMG_1.JPG": "one"}
    assert log_rows(log)[1:] == []


def directory_flush_fails(monkeypatch, dest):
    real_flush = executor._flush_directory

    def flush(path):
        if Path(path) == dest:
            raise OSError(errno.EIO, "Input/output error")
        real_flush(path)

    monkeypatch.setattr(executor, "_flush_directory", flush)


def test_failed_directory_flush_keeps_moved_source(media, dest, log, monkeypatch):
    write(media, **{"IMG_1.JPG": "one"})
    exdev_for(monkeypatch, media / "IMG_1.JPG")
    directory_flush_fails(monkeypatch, dest)

    result = execute_transfers([transfer(media, dest, "IMG_1.JPG", "a.jpg")], log)

    assert result.transferred == ()
    assert [e.message for e in result.errors] == [
        "copied, but source not removed: not flushed to disk: [Errno 5] Input/output error"
    ]
    assert contents(media) == {"IMG_1.JPG": "one"}
    assert contents(dest) == {"a.jpg": "one"}
    assert log_rows(log)[1:] == [["copy", str(media / "IMG_1.JPG"), str(dest / "a.jpg")]]


def test_failed_directory_flush_after_copy_counts_and_reports(media, dest, log, monkeypatch):
    write(media, **{"IMG_1.JPG": "one"})
    directory_flush_fails(monkeypatch, dest)
    copy = transfer(media, dest, "IMG_1.JPG", "a.jpg", "copy")

    result = execute_transfers([copy], log)

    assert result.transferred == (copy,)
    assert [e.message for e in result.errors] == ["copied, but not flushed to disk: [Errno 5] Input/output error"]
    assert log_rows(log)[1:] == [["copy", str(media / "IMG_1.JPG"), str(dest / "a.jpg")]]


def test_directory_flush_runs_on_a_real_directory(dest):
    executor._flush_directory(dest)


# --- locked files ---

needs_flags = pytest.mark.skipif(
    not hasattr(os, "chflags") or not hasattr(stat, "UF_IMMUTABLE"), reason="needs BSD file flags"
)


@pytest.fixture
def unlock_after(tmp_path):
    """Unlock every file under tmp_path at teardown so pytest can remove it."""
    chflags = os.chflags  # a test may still have os.chflags patched at teardown
    yield
    for path in tmp_path.rglob("*"):
        if path.is_file() and not path.is_symlink():
            chflags(path, 0)


def lock(path):
    os.chflags(path, stat.UF_IMMUTABLE)


def is_locked(path):
    return bool(os.lstat(path).st_flags & stat.UF_IMMUTABLE)


def hidden(directory):
    return [name for name in os.listdir(directory) if name.startswith(".")]


@needs_flags
def test_locked_file_copies_with_its_lock_and_no_temp_left(media, dest, log, unlock_after):
    write(media, **{"IMG_1.JPG": "one"})
    lock(media / "IMG_1.JPG")
    copy = transfer(media, dest, "IMG_1.JPG", "a.jpg", "copy")

    result = execute_transfers([copy], log)

    assert result.transferred == (copy,) and result.errors == ()
    assert contents(dest) == {"a.jpg": "one"}
    assert is_locked(dest / "a.jpg") and is_locked(media / "IMG_1.JPG")
    assert hidden(dest) == []


@needs_flags
def test_locked_copy_whose_target_appears_leaves_no_temp(media, dest, log, monkeypatch, unlock_after):
    write(media, **{"IMG_1.JPG": "one"})
    lock(media / "IMG_1.JPG")
    real_write = executor._write_synced

    def copy_then_race(reader, writer):
        real_write(reader, writer)
        write(dest, **{"a.jpg": "theirs"})

    monkeypatch.setattr(executor, "_write_synced", copy_then_race)

    result = execute_transfers([transfer(media, dest, "IMG_1.JPG", "a.jpg", "copy")], log)

    assert [e.message for e in result.errors] == ["target exists"]
    assert contents(dest) == {"a.jpg": "theirs"}
    assert hidden(dest) == []


@needs_flags
def test_cross_device_move_of_locked_file_keeps_source(media, dest, log, monkeypatch, unlock_after):
    write(media, **{"IMG_1.JPG": "one"})
    lock(media / "IMG_1.JPG")
    exdev_for(monkeypatch, media / "IMG_1.JPG")

    result = execute_transfers([transfer(media, dest, "IMG_1.JPG", "a.jpg")], log)

    assert result.transferred == ()
    assert [e.message.split(":")[0] for e in result.errors] == ["copied, but source not removed"]
    assert contents(media) == {"IMG_1.JPG": "one"}
    assert is_locked(dest / "a.jpg")
    assert hidden(dest) == []
    assert log_rows(log)[1:] == [["copy", str(media / "IMG_1.JPG"), str(dest / "a.jpg")]]


@needs_flags
@pytest.mark.parametrize("operation, message", [
    ("copy", "copied, but flags not restored: [Errno 1] Operation not permitted"),
    ("move", "copied, but source not removed: flags not restored: [Errno 1] Operation not permitted"),
])
def test_failed_flag_restore_is_reported(media, dest, log, monkeypatch, unlock_after, operation, message):
    write(media, **{"IMG_1.JPG": "one"})
    lock(media / "IMG_1.JPG")
    if operation == "move":
        exdev_for(monkeypatch, media / "IMG_1.JPG")
    real_chflags = os.chflags

    def chflags(path, flags, **kwargs):
        if Path(path) == dest / "a.jpg":
            raise PermissionError(errno.EPERM, "Operation not permitted")
        real_chflags(path, flags, **kwargs)

    monkeypatch.setattr(os, "chflags", chflags)

    result = execute_transfers([transfer(media, dest, "IMG_1.JPG", "a.jpg", operation)], log)

    assert [e.message for e in result.errors] == [message]
    assert contents(dest) == {"a.jpg": "one"}
    assert contents(media) == {"IMG_1.JPG": "one"}
    assert log_rows(log)[1:] == [["copy", str(media / "IMG_1.JPG"), str(dest / "a.jpg")]]


# --- flush fallback ---


def full_fsync_fails(monkeypatch, code):
    fsyncs = []
    monkeypatch.setattr(executor.fcntl, "F_FULLFSYNC", 51, raising=False)

    def fcntl_call(fd, cmd, *args):
        raise OSError(code, os.strerror(code))

    monkeypatch.setattr(executor.fcntl, "fcntl", fcntl_call)
    monkeypatch.setattr(os, "fsync", lambda fd: fsyncs.append(fd))
    return fsyncs


def test_flush_falls_back_to_fsync_when_full_fsync_is_unsupported(dest, monkeypatch):
    fsyncs = full_fsync_fails(monkeypatch, errno.ENOTSUP)

    executor._flush_directory(dest)

    assert len(fsyncs) == 1


def test_flush_reports_a_real_io_error_without_falling_back(dest, monkeypatch):
    fsyncs = full_fsync_fails(monkeypatch, errno.EIO)

    with pytest.raises(OSError) as error:
        executor._flush_directory(dest)

    assert error.value.errno == errno.EIO
    assert fsyncs == []


def test_flush_uses_fsync_where_full_fsync_does_not_exist(dest, monkeypatch):
    fsyncs = []
    monkeypatch.delattr(executor.fcntl, "F_FULLFSYNC", raising=False)
    monkeypatch.setattr(os, "fsync", lambda fd: fsyncs.append(fd))

    executor._flush_directory(dest)

    assert len(fsyncs) == 1


# --- SMB-like flush behavior ---


def test_read_only_source_copies_with_its_mode(media, dest, log):
    write(media, **{"IMG_1.JPG": "one"})
    (media / "IMG_1.JPG").chmod(0o444)
    copy = transfer(media, dest, "IMG_1.JPG", "a.jpg", "copy")

    result = execute_transfers([copy], log)

    assert result.transferred == (copy,) and result.errors == ()
    assert stat.S_IMODE(os.stat(dest / "a.jpg").st_mode) == 0o444
    assert hidden(dest) == []


@pytest.mark.skipif(not hasattr(executor.fcntl, "F_FULLFSYNC"), reason="needs F_FULLFSYNC")
def test_copy_succeeds_where_full_fsync_behaves_like_smb(media, dest, log, monkeypatch):
    write(media, **{"IMG_1.JPG": "one"})
    (media / "IMG_1.JPG").chmod(0o444)
    real_fcntl = executor.fcntl.fcntl
    full_fsync = executor.fcntl.F_FULLFSYNC

    def smb_fcntl(fd, cmd, *args):
        if cmd == full_fsync:
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(errno.ENOTSUP, "Operation not supported")
            if real_fcntl(fd, executor.fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY:
                raise OSError(errno.EACCES, "Permission denied")
        return real_fcntl(fd, cmd, *args)

    monkeypatch.setattr(executor.fcntl, "fcntl", smb_fcntl)
    copy = transfer(media, dest, "IMG_1.JPG", "a.jpg", "copy")

    result = execute_transfers([copy], log)

    assert result.transferred == (copy,) and result.errors == ()
    assert contents(dest) == {"a.jpg": "one"}


def test_temp_name_taken_by_another_file_is_left_alone(media, dest, log, monkeypatch):
    write(media, **{"IMG_1.JPG": "one"})
    taken = dest / f"{executor.TEMP_PREFIX}other-1.JPG"
    write(dest, **{taken.name: "not ours"})
    monkeypatch.setattr(executor._Transfers, "temp_path", lambda self, op: taken)

    result = execute_transfers([transfer(media, dest, "IMG_1.JPG", "a.jpg", "copy")], log)

    assert result.transferred == ()
    assert len(result.errors) == 1 and "File exists" in result.errors[0].message
    assert contents(dest) == {taken.name: "not ours"}
    assert contents(media) == {"IMG_1.JPG": "one"}
    assert log_rows(log)[1:] == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file permissions")
def test_unreadable_source_leaves_a_taken_temp_name_alone(media, dest, log, monkeypatch):
    write(media, **{"IMG_1.JPG": "one"})
    (media / "IMG_1.JPG").chmod(0)
    taken = dest / f"{executor.TEMP_PREFIX}other-1.JPG"
    write(dest, **{taken.name: "not ours"})
    monkeypatch.setattr(executor._Transfers, "temp_path", lambda self, op: taken)
    try:
        result = execute_transfers([transfer(media, dest, "IMG_1.JPG", "a.jpg", "copy")], log)
    finally:
        (media / "IMG_1.JPG").chmod(0o644)

    assert len(result.errors) == 1 and "Permission denied" in result.errors[0].message
    assert contents(dest) == {taken.name: "not ours"}
    assert log_rows(log)[1:] == []


@pytest.mark.parametrize("code", [errno.EEXIST, errno.EIO])
def test_failed_rename_removes_this_runs_temp(media, dest, log, monkeypatch, code):
    write(media, **{"IMG_1.JPG": "one"})
    real_rename = os.rename

    def refuse_temp(src, dst):
        if Path(src).name.startswith(executor.TEMP_PREFIX):
            raise OSError(code, os.strerror(code))
        real_rename(src, dst)

    monkeypatch.setattr(os, "rename", refuse_temp)

    result = execute_transfers([transfer(media, dest, "IMG_1.JPG", "a.jpg", "copy")], log)

    assert len(result.errors) == 1
    assert contents(dest) == {}
    assert contents(media) == {"IMG_1.JPG": "one"}
