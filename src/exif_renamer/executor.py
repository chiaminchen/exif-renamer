"""Execute planned in-place renames without ever overwriting, and log them."""

import csv
import os
import secrets
import stat
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TextIO

from exif_renamer.planner import PlannedOperation

DEFAULT_LOG_DIR = Path.home() / "Library" / "Logs" / "exif-renamer"
LOG_HEADER = ("operation", "source", "target")
TEMP_PREFIX = ".exif-renamer-tmp-"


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
