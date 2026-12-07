"""Execute planned renames and transfers without ever overwriting, and log them."""

import csv
import errno
import fcntl
import os
import secrets
import shutil
import stat
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, TextIO

from exif_renamer.planner import PlannedOperation

DEFAULT_LOG_DIR = Path.home() / "Library" / "Logs" / "exif-renamer"
LOG_HEADER = ("operation", "source", "target")
TEMP_PREFIX = ".exif-renamer-tmp-"
# Errors that mean F_FULLFSYNC is unsupported here, not that the flush failed.
UNSUPPORTED_FLUSH_ERRNOS = frozenset({errno.ENOTSUP, errno.EOPNOTSUPP, errno.EINVAL, errno.ENOTTY})
# Errors that will repeat for every later transfer into the same destination.
FATAL_ERRNOS = frozenset({errno.ENOSPC, errno.EDQUOT, errno.EROFS})


class RenameLogError(RuntimeError):
    pass


class RenameLog:
    """One CSV per real run; each row is written and flushed as it completes."""

    def __init__(self, path: Path, handle: TextIO) -> None:
        self.path = path
        self._handle = handle
        self._writer = csv.writer(handle)

    @classmethod
    def create(cls, log_dir: Path, now: datetime) -> "RenameLog":
        path = log_dir / f"{now:%Y%m%d-%H%M%S}.csv"
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            handle = path.open("x", newline="", encoding="utf-8")
        except OSError as exc:
            raise RenameLogError(f"Cannot create rename log {path}: {exc}") from exc
        log = cls(path, handle)
        try:
            log._write(LOG_HEADER)
        except OSError as exc:
            handle.close()
            raise RenameLogError(f"Cannot write rename log {path}: {exc}") from exc
        return log

    def _write(self, row: Iterable[str]) -> None:
        self._writer.writerow(row)
        self._handle.flush()

    def append(self, operation: str, source: Path, target: Path) -> None:
        try:
            self._write((operation, str(source.absolute()), str(target.absolute())))
        except OSError as exc:
            raise RenameLogError(f"Cannot write rename log {self.path}: {exc}") from exc

    def close(self) -> None:
        self._handle.close()


@dataclass(frozen=True)
class RenameError:
    source: Path
    target: Path
    message: str


@dataclass(frozen=True)
class ExecutionResult:
    renamed: tuple[PlannedOperation, ...]
    errors: tuple[RenameError, ...]


def _is_regular_file(path: Path) -> bool:
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


@dataclass
class _Run:
    log: RenameLog
    token: str = field(default_factory=lambda: secrets.token_hex(4))
    renamed: list[PlannedOperation] = field(default_factory=list)
    errors: list[RenameError] = field(default_factory=list)
    _temp_count: int = 0

    def fail(self, op: PlannedOperation, message: str) -> None:
        self.errors.append(RenameError(op.source, op.target, message))

    def temp_path(self, op: PlannedOperation) -> Path:
        while True:
            self._temp_count += 1
            name = f"{TEMP_PREFIX}{self.token}-{self._temp_count}{op.source.suffix}"
            candidate = op.source.parent / name
            if not os.path.lexists(candidate):
                return candidate

    def stage(self, ops: list[PlannedOperation]) -> list[tuple[PlannedOperation, Path]]:
        """Phase 1: move sources whose target is held by another source aside."""
        staged = []
        for op in ops:
            temp = self.temp_path(op)
            try:
                os.rename(op.source, temp)
            except OSError as exc:
                self.fail(op, f"cannot move to temporary name: {exc}")
                continue
            staged.append((op, temp))
        return staged

    def release_blocked(
        self, staged: list[tuple[PlannedOperation, Path]]
    ) -> list[tuple[PlannedOperation, Path]]:
        """Restore staged files whose target can no longer free up; return the rest.

        Every staged source sits at its temp name, so anything still at a staged
        target stays there. Restoring before any staged rename keeps the original
        names free; a restore can block another staged op, so repeat to a fixpoint.
        """
        remaining = list(staged)
        changed = True
        while changed:
            changed = False
            for item in list(remaining):
                op, temp = item
                if os.path.lexists(op.target):
                    remaining.remove(item)
                    self.fail_from(op, temp, "target exists")
                    changed = True
        return remaining

    def finish(self, op: PlannedOperation, current: Path) -> None:
        """Phase 2: move the file at `current` to its target if the target is free."""
        if os.path.lexists(op.target):
            self.fail_from(op, current, "target exists")
            return
        try:
            os.rename(current, op.target)
        except OSError as exc:
            self.fail_from(op, current, str(exc))
            return
        self.renamed.append(op)
        try:
            self.log.append("rename", op.source, op.target)
        except RenameLogError as exc:
            self.fail(op, f"renamed, but not logged: {exc}")

    def fail_from(self, op: PlannedOperation, current: Path, message: str) -> None:
        """Record a failure, restoring a staged file to its original name if possible."""
        if current != op.source:
            restored = False
            if not os.path.lexists(op.source):
                try:
                    os.rename(current, op.source)
                    restored = True
                except OSError:
                    pass
            if not restored:
                message += f"; file left at {current}"
        self.fail(op, message)


def execute_renames(operations: Iterable[PlannedOperation], log: RenameLog) -> ExecutionResult:
    """Run the plan's renames for one directory; never replaces an existing file."""
    run = _Run(log)
    pending = []
    for op in operations:
        if op.operation != "rename":
            continue
        if _is_regular_file(op.source):
            pending.append(op)
        else:
            run.fail(op, "source is missing or not a regular file")

    source_names = {op.source.name.casefold() for op in pending}
    free, needs_temp = [], []
    for op in pending:
        if not os.path.lexists(op.target):
            free.append(op)
        elif op.target.name.casefold() in source_names:
            needs_temp.append(op)
        else:
            run.fail(op, "target exists")

    staged = run.stage(needs_temp)
    for op in free:
        run.finish(op, op.source)
    for op, temp in run.release_blocked(staged):
        run.finish(op, temp)
    return ExecutionResult(tuple(run.renamed), tuple(run.errors))


def _sync(fd: int) -> None:
    """Force an open file's or directory's data to stable storage.

    On macOS plain fsync only reaches the drive's cache, so prefer F_FULLFSYNC,
    which some file systems reject: SMB shares refuse it on directories, and
    on files opened read-only, which is why copies are synced while still
    open for writing.
    """
    full_fsync = getattr(fcntl, "F_FULLFSYNC", None)
    if full_fsync is not None:
        try:
            fcntl.fcntl(fd, full_fsync)
            return
        except OSError as exc:
            if exc.errno not in UNSUPPORTED_FLUSH_ERRNOS:
                raise
    os.fsync(fd)


def _flush_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        _sync(fd)
    finally:
        os.close(fd)


def _write_synced(reader: BinaryIO, writer: BinaryIO) -> None:
    """Copy reader's data into writer and sync it through writer's descriptor.

    Unlike copy2, syncing through the descriptor that wrote the data means a
    read-only source mode or an SMB share cannot block the sync.
    """
    shutil.copyfileobj(reader, writer, 1024 * 1024)
    writer.flush()
    _sync(writer.fileno())


def _clear_flags(path: Path) -> int:
    """Clear BSD file flags such as Finder's lock (uchg); return the flags it had."""
    flags = getattr(os.lstat(path), "st_flags", 0)
    if flags:
        os.chflags(path, 0, follow_symlinks=False)
    return flags


@dataclass(frozen=True)
class TransferResult:
    transferred: tuple[PlannedOperation, ...]
    errors: tuple[RenameError, ...]
    not_attempted: int


class _TargetTaken(Exception):
    pass


@dataclass
class _Transfers:
    log: RenameLog
    token: str = field(default_factory=lambda: secrets.token_hex(4))
    transferred: list[PlannedOperation] = field(default_factory=list)
    errors: list[RenameError] = field(default_factory=list)
    _temp_count: int = 0

    def fail(self, op: PlannedOperation, message: str) -> None:
        self.errors.append(RenameError(op.source, op.target, message))

    def temp_path(self, op: PlannedOperation) -> Path:
        while True:
            self._temp_count += 1
            candidate = op.target.parent / f"{TEMP_PREFIX}{self.token}-{self._temp_count}{op.source.suffix}"
            if not os.path.lexists(candidate):
                return candidate

    def copy_into_place(self, op: PlannedOperation) -> str | None:
        """Copy through a temp file in the destination so no partial file gets the target name.

        The copy's data is synced before it takes the target name, then the
        destination directory is synced so the name survives a power loss.
        copystat carries file flags, and a locked temp file could be neither
        renamed nor removed, so flags are cleared on the temp file and put
        back on the target. Return a message if one of the steps after the
        rename failed.
        """
        temp = self.temp_path(op)
        created = False
        try:
            # The source opens first and the temp file is created exclusively,
            # so a failure before `created` leaves nothing of this run behind.
            with op.source.open("rb") as reader, temp.open("xb") as writer:
                created = True
                _write_synced(reader, writer)
            shutil.copystat(op.source, temp, follow_symlinks=False)
            flags = _clear_flags(temp)
            if os.path.lexists(op.target):
                raise _TargetTaken
            os.rename(temp, op.target)
        except BaseException:
            if created:
                with suppress(OSError):
                    _clear_flags(temp)
                with suppress(OSError):
                    os.unlink(temp)
            raise
        problem = None
        if flags:
            try:
                os.chflags(op.target, flags, follow_symlinks=False)
            except OSError as exc:
                problem = f"flags not restored: {exc}"
        try:
            _flush_directory(op.target.parent)
        except OSError as exc:
            problem = problem or f"not flushed to disk: {exc}"
        return problem

    def move_into_place(self, op: PlannedOperation) -> str | None:
        """Move op.source to op.target; return a message if the source had to stay."""
        try:
            os.rename(op.source, op.target)
            return None
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise
        problem = self.copy_into_place(op)
        if problem is not None:
            return f"copied, but source not removed: {problem}"
        try:
            os.unlink(op.source)
        except OSError as exc:
            return f"copied, but source not removed: {exc}"
        return None

    def transfer(self, op: PlannedOperation) -> None:
        """Transfer one file; raise OSError only for a fatal error."""
        if not _is_regular_file(op.source):
            self.fail(op, "source is missing or not a regular file")
            return
        if os.path.lexists(op.target):
            self.fail(op, "target exists")
            return
        kept_source = incomplete = None
        try:
            if op.operation == "move":
                kept_source = self.move_into_place(op)
            else:
                incomplete = self.copy_into_place(op)
        except _TargetTaken:
            self.fail(op, "target exists")
            return
        except OSError as exc:
            self.fail(op, str(exc))
            if exc.errno in FATAL_ERRNOS:
                raise
            return
        if kept_source is not None:
            self.fail(op, kept_source)
            self.append_log("copy", op)
            return
        self.transferred.append(op)
        self.append_log(op.operation, op)
        if incomplete is not None:
            self.fail(op, f"copied, but {incomplete}")

    def append_log(self, operation: str, op: PlannedOperation) -> None:
        try:
            self.log.append(operation, op.source, op.target)
        except RenameLogError as exc:
            done = "moved" if operation == "move" else "copied"
            self.fail(op, f"{done}, but not logged: {exc}")


def execute_transfers(operations: Iterable[PlannedOperation], log: RenameLog) -> TransferResult:
    """Run the plan's moves and copies; never replaces an existing file.

    A fatal error such as a full disk stops the run; the rest are not attempted.
    """
    run = _Transfers(log)
    pending = [op for op in operations if op.operation in ("move", "copy")]
    for index, op in enumerate(pending):
        try:
            run.transfer(op)
        except OSError:
            return TransferResult(tuple(run.transferred), tuple(run.errors), len(pending) - index - 1)
    return TransferResult(tuple(run.transferred), tuple(run.errors), 0)
