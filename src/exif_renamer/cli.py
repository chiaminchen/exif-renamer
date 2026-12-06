"""Command-line entry point: scan, resolve, plan, then preview or rename."""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TextIO

from exif_renamer.capture import Reader, resolve_captures
from exif_renamer.executor import (
    DEFAULT_LOG_DIR,
    RenameError,
    RenameLog,
    RenameLogError,
    execute_renames,
)
from exif_renamer.exiftool import ExiftoolError, ExiftoolNotFoundError, ensure_exiftool, read_metadata
from exif_renamer.planner import DirectoryPlan, PlannedOperation, plan_directory
from exif_renamer.scan import DirectoryScan, match_sidecars, scan_directory


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exif-renamer",
        description="Rename photos and videos to YYYY-MM-DD_HHMMSS_NN.<ext> from capture time.",
    )
    parser.add_argument("directory", type=Path, help="directory to rename in place")
    parser.add_argument("--dry-run", action="store_true", help="preview without renaming")
    parser.add_argument(
        "--assume-video-local",
        action="store_true",
        help="treat naive QuickTime video dates as local time instead of UTC",
    )
    parser.add_argument(
        "--fallback-mtime",
        action="store_true",
        help="use file modification time when capture metadata is missing",
    )
    return parser


def _default_reader() -> Reader:
    executable = ensure_exiftool()
    return lambda paths: read_metadata(paths, executable=executable)


def _print_skipped(plan: DirectoryPlan, out: TextIO, err: TextIO) -> int:
    """Print skipped files; return how many were read errors."""
    errors = 0
    for skipped in plan.skipped:
        if skipped.reason == "error":
            errors += 1
            print(f"error: {skipped.path}: {skipped.detail}", file=err)
        else:
            print(f"skipped (missing metadata): {skipped.path}", file=out)
    return errors


def _execute(renames: list[PlannedOperation], log_dir: Path, now: datetime, err: TextIO):
    try:
        log = RenameLog.create(log_dir, now)
    except RenameLogError as exc:
        print(f"error: {exc}", file=err)
        return None
    try:
        return log.path, execute_renames(renames, log)
    finally:
        log.close()


def run(
    directory: Path,
    *,
    dry_run: bool = False,
    assume_video_local: bool = False,
    fallback_mtime: bool = False,
    reader: Reader | None = None,
    log_dir: Path = DEFAULT_LOG_DIR,
    now: datetime | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    """Rename one directory in place; return the process exit code."""
    out = out or sys.stdout
    err = err or sys.stderr
    directory = directory.absolute()
    try:
        scan = scan_directory(directory)
        captures = resolve_captures(
            scan.media,
            assume_video_local=assume_video_local,
            fallback_mtime=fallback_mtime,
            reader=reader or _default_reader(),
        )
    except (ExiftoolNotFoundError, ExiftoolError, OSError) as exc:
        print(f"error: {exc}", file=err)
        return 1

    plan = plan_directory(captures, existing_names=scan.existing_names, source_root=directory)
    renames = [op for op in plan.operations if op.operation == "rename"]
    if dry_run:
        return _report(_Outcome(plan, scan, renames, (), None, dry_run), out, err)

    executed = _execute(renames, log_dir, now or datetime.now(), err)
    if executed is None:
        return 1
    log_path, result = executed
    renamed = set(result.renamed)
    done = [op for op in renames if op in renamed]
    return _report(_Outcome(plan, scan, done, result.errors, log_path, dry_run), out, err)


@dataclass(frozen=True)
class _Outcome:
    plan: DirectoryPlan
    scan: DirectoryScan
    done: list[PlannedOperation]
    failures: Sequence[RenameError]
    log_path: Path | None
    dry_run: bool


def _report(outcome: _Outcome, out: TextIO, err: TextIO) -> int:
    """Print per-file lines, warnings, and the summary; return the exit code."""
    label = "[in-place, dry-run]" if outcome.dry_run else "[in-place]"
    for op in outcome.done:
        print(f"{label} {op.source} -> {op.target}", file=out)
    for failure in outcome.failures:
        print(f"error: {failure.source} -> {failure.target}: {failure.message}", file=err)
    read_errors = _print_skipped(outcome.plan, out, err)
    for warning in match_sidecars([op.source for op in outcome.done], outcome.scan.sidecars):
        print(f"sidecar not renamed: {warning.sidecar} (media: {warning.media})", file=out)

    unchanged = sum(op.operation == "unchanged" for op in outcome.plan.operations)
    missing = len(outcome.plan.skipped) - read_errors
    errors = read_errors + len(outcome.failures)
    verb = "would rename" if outcome.dry_run else "renamed"
    print(
        f"Summary: {len(outcome.done)} {verb}, {unchanged} unchanged, "
        f"{missing} skipped (missing metadata), {outcome.scan.ignored} ignored, {errors} errors",
        file=out,
    )
    if outcome.log_path is not None:
        print(f"rename log: {outcome.log_path}", file=out)
    return 1 if errors else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if not args.directory.is_dir():
        parser.error(f"not a directory: {args.directory}")
    return run(
        args.directory,
        dry_run=args.dry_run,
        assume_video_local=args.assume_video_local,
        fallback_mtime=args.fallback_mtime,
    )
