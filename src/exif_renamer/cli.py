"""Command-line entry point: scan, resolve, plan, then preview or rename."""

import argparse
import os
import sys
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, TextIO

from exif_renamer.capture import CaptureInfo, Reader, resolve_captures
from exif_renamer.executor import (
    DEFAULT_LOG_DIR,
    RenameError,
    RenameLog,
    RenameLogError,
    execute_renames,
    execute_transfers,
)
from exif_renamer.exiftool import ExiftoolError, ExiftoolNotFoundError, ensure_exiftool, read_metadata
from exif_renamer.planner import (
    DirectoryPlan,
    PlannedOperation,
    SkippedFile,
    plan_consolidation,
    plan_directory,
)
from exif_renamer.scan import (
    DirectoryScan,
    SourceTree,
    TreeScan,
    identity,
    library_containing,
    match_sidecars,
    scan_directory,
    scan_sources,
)

LABELS = {"rename": "in-place", "move": "move", "copy": "copy"}
PAST = {"rename": "renamed", "move": "moved", "copy": "copied"}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exif-renamer",
        description="Rename photos and videos to YYYY-MM-DD_HHMMSS_NN.<ext> from capture time.",
    )
    parser.add_argument(
        "directories", nargs="+", type=Path, metavar="directory", help="source directories"
    )
    parser.add_argument(
        "-o", "--output", type=Path, metavar="DEST", help="move every source's media into DEST"
    )
    parser.add_argument("--copy", action="store_true", help="copy instead of move; requires -o")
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


def _print_skipped(plan: DirectoryPlan, out: TextIO, err: TextIO) -> dict[str, int]:
    """Print skipped and unreadable files; return counts by skip reason."""
    counts = {"missing_metadata": 0, "error": 0, "duplicate": 0}
    for skipped in plan.skipped:
        counts[skipped.reason] += 1
        if skipped.reason == "error":
            print(f"error: {skipped.path}: {skipped.detail}", file=err)
        elif skipped.reason == "duplicate":
            print(f"skipped (duplicate): {skipped.path} (same as {skipped.detail})", file=out)
        else:
            print(f"skipped (missing metadata): {skipped.path}", file=out)
    for path, message in plan.unreadable:
        counts["error"] += 1
        print(f"error: {path}: {message}", file=err)
    return counts


@dataclass(frozen=True)
class _Executed:
    log_path: Path
    done: list[PlannedOperation]
    failures: list[RenameError]
    not_attempted: int


def _execute(operations: list[PlannedOperation], log_dir: Path, now: datetime, err: TextIO) -> _Executed | None:
    """Run renames per directory, then transfers; renames first so names they free are free."""
    try:
        log = RenameLog.create(log_dir, now)
    except RenameLogError as exc:
        print(f"error: {exc}", file=err)
        return None
    by_directory: dict[Path, list[PlannedOperation]] = defaultdict(list)
    for op in operations:
        if op.operation == "rename":
            by_directory[op.source.parent].append(op)
    done: list[PlannedOperation] = []
    failures: list[RenameError] = []
    try:
        # execute_renames resolves name clashes within one directory only.
        for directory in sorted(by_directory):
            result = execute_renames(by_directory[directory], log)
            done.extend(result.renamed)
            failures.extend(result.errors)
        transfers = execute_transfers(operations, log)
        done.extend(transfers.transferred)
        failures.extend(transfers.errors)
    finally:
        log.close()
    completed = set(done)
    return _Executed(log.path, [op for op in operations if op in completed], failures, transfers.not_attempted)


def _by_directory(captures: list[CaptureInfo]) -> dict[Path, list[CaptureInfo]]:
    by_directory: dict[Path, list[CaptureInfo]] = defaultdict(list)
    for info in captures:
        by_directory[info.path.parent].append(info)
    return by_directory


def _plan_sources(sources: Sequence[SourceTree], captures: list[CaptureInfo]) -> DirectoryPlan:
    """Plan each directory on its own so _NN slots never cross directories."""
    by_directory = _by_directory(captures)
    operations: list[PlannedOperation] = []
    skipped: list[SkippedFile] = []
    for source in sources:
        for scan in source.tree.scans:
            plan = plan_directory(
                by_directory[scan.directory], existing_names=scan.existing_names, source_root=source.root
            )
            operations.extend(plan.operations)
            skipped.extend(plan.skipped)
    return DirectoryPlan(tuple(operations), tuple(skipped))


def _plan_consolidation(
    sources: Sequence[SourceTree],
    captures: list[CaptureInfo],
    destination: Path,
    existing: DirectoryScan | None,
    transfer: Literal["move", "copy"],
) -> DirectoryPlan:
    by_directory = _by_directory(captures)
    directories = [
        (by_directory[scan.directory], source.root) for source in sources for scan in source.tree.scans
    ]
    return plan_consolidation(
        directories,
        destination=destination,
        existing_names=existing.existing_names if existing is not None else (),
        destination_files=existing.media if existing is not None else (),
        transfer=transfer,
    )


def _destination(sources: Sequence[SourceTree], output: Path, dest_identity: tuple[int, int] | None) -> Path:
    """The destination path; a scanned source that is the destination lends its spelling.

    Only a kept source counts: its spelling is the one its scanned files carry.
    """
    destination = output.resolve()
    if dest_identity is None:
        return destination
    return next((source.root for source in sources if identity(source.root) == dest_identity), destination)


def _merge(sources: Sequence[SourceTree]) -> TreeScan:
    """One tree for reporting; sources never share a directory."""
    trees = [source.tree for source in sources]
    return TreeScan(
        tuple(sorted((scan for tree in trees for scan in tree.scans), key=lambda scan: scan.directory)),
        tuple(sorted((error for tree in trees for error in tree.errors), key=lambda error: error.path)),
        tuple(sorted(library for tree in trees for library in tree.libraries)),
    )


def run(
    directories: Sequence[Path],
    *,
    output: Path | None = None,
    copy: bool = False,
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
    """Rename sources in place, or with output consolidate them into it; return the exit code."""
    out = out or sys.stdout
    err = err or sys.stderr
    transfer: Literal["move", "copy"] | None = None if output is None else ("copy" if copy else "move")
    roots = [directory.resolve() for directory in directories]
    dest_identity = None if output is None else identity(output.resolve())
    try:
        sources = scan_sources(roots, recursive=recursive, exclude=dest_identity)
        tree = _merge(sources)
        captures = resolve_captures(
            [path for scan in tree.scans for path in scan.media],
            assume_video_local=assume_video_local,
            fallback_mtime=fallback_mtime,
            reader=reader or _default_reader(),
        )
    except (ExiftoolNotFoundError, ExiftoolError, OSError) as exc:
        print(f"error: {exc}", file=err)
        return 1

    destination = None if output is None else _destination(sources, output, dest_identity)
    if destination is None or transfer is None:
        plan = _plan_sources(sources, captures)
    else:
        try:
            existing = scan_directory(destination) if dest_identity is not None else None
        except OSError as exc:
            print(f"error: {destination}: {exc.strerror or exc}", file=err)
            return 1
        plan = _plan_consolidation(sources, captures, destination, existing, transfer)

    operations = [op for op in plan.operations if op.operation != "unchanged"]
    if dry_run:
        return _report(_Outcome(plan, tree, operations, (), None, dry_run, transfer), out, err)

    if destination is not None:
        try:
            destination.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            print(f"error: cannot create output directory {destination}: {exc.strerror or exc}", file=err)
            return 1
    executed = _execute(operations, log_dir, now or datetime.now(), err)
    if executed is None:
        return 1
    outcome = _Outcome(
        plan, tree, executed.done, executed.failures, executed.log_path, dry_run, transfer, executed.not_attempted
    )
    return _report(outcome, out, err)


@dataclass(frozen=True)
class _Outcome:
    plan: DirectoryPlan
    tree: TreeScan
    done: list[PlannedOperation]
    failures: Sequence[RenameError]
    log_path: Path | None
    dry_run: bool
    transfer: Literal["move", "copy"] | None = None
    not_attempted: int = 0


def _report(outcome: _Outcome, out: TextIO, err: TextIO) -> int:
    """Print per-file lines, warnings, and the summary; return the exit code."""
    suffix = ", dry-run" if outcome.dry_run else ""
    for op in outcome.done:
        print(f"[{LABELS[op.operation]}{suffix}] {op.source} -> {op.target}", file=out)
    for failure in outcome.failures:
        print(f"error: {failure.source} -> {failure.target}: {failure.message}", file=err)
    if outcome.not_attempted:
        print(
            f"error: stopped after fatal I/O error; {outcome.not_attempted} transfers not attempted", file=err
        )
    for scan_error in outcome.tree.errors:
        print(f"error: {scan_error.path}: {scan_error.message}", file=err)
    skips = _print_skipped(outcome.plan, out, err)
    for library in outcome.tree.libraries:
        print(f"skipped (library): {library}", file=out)
    sidecars = [sidecar for scan in outcome.tree.scans for sidecar in scan.sidecars]
    for warning in match_sidecars([op.source for op in outcome.done], sidecars):
        print(f"sidecar not renamed: {warning.sidecar} (media: {warning.media})", file=out)

    unchanged = sum(op.operation == "unchanged" for op in outcome.plan.operations)
    errors = skips["error"] + len(outcome.failures) + len(outcome.tree.errors)
    ignored = sum(scan.ignored for scan in outcome.tree.scans)
    kinds = ["rename"] if outcome.transfer is None else [outcome.transfer, "rename"]
    counts = ", ".join(
        f"{sum(op.operation == kind for op in outcome.done)} "
        + (f"would {kind}" if outcome.dry_run else PAST[kind])
        for kind in kinds
    )
    duplicates = "" if outcome.transfer is None else f"{skips['duplicate']} skipped (duplicate), "
    print(
        f"Summary: {counts}, {unchanged} unchanged, "
        f"{skips['missing_metadata']} skipped (missing metadata), {duplicates}{ignored} ignored, {errors} errors",
        file=out,
    )
    if outcome.log_path is not None:
        print(f"rename log: {outcome.log_path}", file=out)
    return 1 if errors else 0


def _preflight(directories: Sequence[Path], output: Path | None, copy: bool) -> str | None:
    """The first reason, sources in argument order then options, that the run cannot start."""
    for directory in directories:
        if not directory.is_dir():
            return f"not a directory: {directory}"
        library = library_containing(directory)
        if library is not None:
            return f"refusing to rename inside application library: {library}"
    if copy and output is None:
        return "--copy requires -o/--output"
    if output is not None:
        if os.path.lexists(output) and not output.is_dir():
            return f"output is not a directory: {output}"
        library = library_containing(output)
        if library is not None:
            return f"refusing to rename inside application library: {library}"
    return None


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    problem = _preflight(args.directories, args.output, args.copy)
    if problem is not None:
        parser.error(problem)
    return run(
        [directory.resolve() for directory in args.directories],
        output=args.output,
        copy=args.copy,
        recursive=args.recursive,
        dry_run=args.dry_run,
        assume_video_local=args.assume_video_local,
        fallback_mtime=args.fallback_mtime,
    )
