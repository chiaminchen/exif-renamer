"""Command-line entry point: scan, resolve, plan, then preview or rename."""

import argparse
import sys
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TextIO

from exif_renamer.capture import CaptureInfo, Reader, resolve_captures
from exif_renamer.executor import (
    DEFAULT_LOG_DIR,
    RenameError,
    RenameLog,
    RenameLogError,
    execute_renames,
)
from exif_renamer.exiftool import ExiftoolError, ExiftoolNotFoundError, ensure_exiftool, read_metadata
from exif_renamer.planner import DirectoryPlan, PlannedOperation, SkippedFile, plan_directory
from exif_renamer.scan import TreeScan, library_containing, match_sidecars, scan_tree


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exif-renamer",
        description="Rename photos and videos to YYYY-MM-DD_HHMMSS_NN.<ext> from capture time.",
    )
    parser.add_argument("directory", type=Path, help="directory to rename in place")
    parser.add_argument(
        "-r", "--recursive", action="store_true", help="also rename inside every subdirectory"
    )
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
    by_directory: dict[Path, list[PlannedOperation]] = defaultdict(list)
    for op in renames:
        by_directory[op.source.parent].append(op)
    renamed: list[PlannedOperation] = []
    errors: list[RenameError] = []
    try:
        # execute_renames resolves name clashes within one directory only.
        for directory in sorted(by_directory):
            result = execute_renames(by_directory[directory], log)
            renamed.extend(result.renamed)
            errors.extend(result.errors)
    finally:
        log.close()
    return log.path, renamed, errors


def _plan_tree(tree: TreeScan, captures: list[CaptureInfo], root: Path) -> DirectoryPlan:
    """Plan each directory on its own so _NN slots never cross directories."""
    by_directory: dict[Path, list[CaptureInfo]] = defaultdict(list)
    for info in captures:
        by_directory[info.path.parent].append(info)
    operations: list[PlannedOperation] = []
    skipped: list[SkippedFile] = []
    for scan in tree.scans:
        plan = plan_directory(
            by_directory[scan.directory], existing_names=scan.existing_names, source_root=root
        )
        operations.extend(plan.operations)
        skipped.extend(plan.skipped)
    return DirectoryPlan(tuple(operations), tuple(skipped))


def run(
    directory: Path,
    *,
    recursive: bool = False,
    dry_run: bool = False,
    assume_video_local: bool = False,
    fallback_mtime: bool = False,
    reader: Reader | None = None,
    log_dir: Path = DEFAULT_LOG_DIR,
    now: datetime | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    """Rename a directory (and with recursive, its subtree) in place; return the exit code."""
    out = out or sys.stdout
    err = err or sys.stderr
    directory = directory.absolute()
    try:
        tree = scan_tree(directory, recursive=recursive)
        captures = resolve_captures(
            [path for scan in tree.scans for path in scan.media],
            assume_video_local=assume_video_local,
            fallback_mtime=fallback_mtime,
            reader=reader or _default_reader(),
        )
    except (ExiftoolNotFoundError, ExiftoolError, OSError) as exc:
        print(f"error: {exc}", file=err)
        return 1

    plan = _plan_tree(tree, captures, directory)
    renames = [op for op in plan.operations if op.operation == "rename"]
    if dry_run:
        return _report(_Outcome(plan, tree, renames, (), None, dry_run), out, err)

    executed = _execute(renames, log_dir, now or datetime.now(), err)
    if executed is None:
        return 1
    log_path, renamed_ops, failures = executed
    renamed = set(renamed_ops)
    done = [op for op in renames if op in renamed]
    return _report(_Outcome(plan, tree, done, failures, log_path, dry_run), out, err)


@dataclass(frozen=True)
class _Outcome:
    plan: DirectoryPlan
    tree: TreeScan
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
    for scan_error in outcome.tree.errors:
        print(f"error: {scan_error.path}: {scan_error.message}", file=err)
    read_errors = _print_skipped(outcome.plan, out, err)
    for library in outcome.tree.libraries:
        print(f"skipped (library): {library}", file=out)
    sidecars = [sidecar for scan in outcome.tree.scans for sidecar in scan.sidecars]
    for warning in match_sidecars([op.source for op in outcome.done], sidecars):
        print(f"sidecar not renamed: {warning.sidecar} (media: {warning.media})", file=out)

    unchanged = sum(op.operation == "unchanged" for op in outcome.plan.operations)
    missing = len(outcome.plan.skipped) - read_errors
    errors = read_errors + len(outcome.failures) + len(outcome.tree.errors)
    ignored = sum(scan.ignored for scan in outcome.tree.scans)
    verb = "would rename" if outcome.dry_run else "renamed"
    print(
        f"Summary: {len(outcome.done)} {verb}, {unchanged} unchanged, "
        f"{missing} skipped (missing metadata), {ignored} ignored, {errors} errors",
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
    library = library_containing(args.directory)
    if library is not None:
        parser.error(f"refusing to rename inside application library: {library}")
    return run(
        args.directory,
        recursive=args.recursive,
        dry_run=args.dry_run,
        assume_video_local=args.assume_video_local,
        fallback_mtime=args.fallback_mtime,
    )
