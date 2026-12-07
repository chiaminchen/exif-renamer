"""Plan renames and consolidation transfers: pairing, sequencing, idempotency."""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from exif_renamer.capture import CaptureInfo
from exif_renamer.naming import parse_formatted_stem, target_extension, target_name

STILL_EXTENSIONS = frozenset({".heic", ".heif", ".jpg", ".jpeg"})
LIVE_PHOTO_WINDOW = timedelta(seconds=3)


@dataclass(frozen=True)
class PlannedOperation:
    operation: Literal["rename", "unchanged", "move", "copy"]
    source: Path
    target: Path
    capture_time: datetime
    seq: int


@dataclass(frozen=True)
class SkippedFile:
    path: Path
    reason: Literal["missing_metadata", "error"]
    detail: str | None = None


@dataclass(frozen=True)
class DirectoryPlan:
    operations: tuple[PlannedOperation, ...]
    skipped: tuple[SkippedFile, ...]


@dataclass
class _Group:
    members: list[CaptureInfo]
    capture_time: datetime


def _name_key(info: CaptureInfo) -> tuple[str, str]:
    return info.path.name.casefold(), info.path.name


def _is_mov(info: CaptureInfo) -> bool:
    return info.path.suffix.lower() == ".mov"


def _is_still(info: CaptureInfo) -> bool:
    return info.path.suffix.lower() in STILL_EXTENSIONS


def _conflicts(a: str | None, b: str | None) -> bool:
    return a is not None and b is not None and a != b


def _live_photo_target(mov: CaptureInfo, groups: list[_Group]) -> _Group | None:
    """The still group a same-stem .mov should join, or None."""
    still_groups = [g for g in groups if any(_is_still(m) for m in g.members)]

    def identifiers(group: _Group) -> set[str]:
        return {m.content_identifier for m in group.members if m.content_identifier}

    if mov.content_identifier:
        for group in still_groups:
            if mov.content_identifier in identifiers(group):
                return group
    if mov.capture_time is None:
        return None
    candidates = [
        g
        for g in still_groups
        if abs(g.capture_time - mov.capture_time) <= LIVE_PHOTO_WINDOW
        and not any(_conflicts(mov.content_identifier, cid) for cid in identifiers(g))
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda g: (abs(g.capture_time - mov.capture_time), g.capture_time))


def _group_stem_bucket(bucket: list[CaptureInfo]) -> list[_Group]:
    by_second: dict[datetime, list[CaptureInfo]] = defaultdict(list)
    for info in bucket:
        if info.capture_time is not None:
            by_second[info.capture_time].append(info)
    groups = [_Group(sorted(members, key=_name_key), t) for t, members in sorted(by_second.items())]

    # A .mov alone in its second, or one without a timestamp, may join a still
    # group as a Live Photo.
    loose_movs = [g.members[0] for g in groups if len(g.members) == 1 and _is_mov(g.members[0])]
    loose_movs += [info for info in bucket if info.capture_time is None]
    for mov in loose_movs:
        others = [g for g in groups if mov not in g.members]
        target = _live_photo_target(mov, others)
        if target is None:
            continue
        groups = [g for g in groups if g.members != [mov]]
        target.members.append(mov)
    return groups


def _is_exact(info: CaptureInfo, capture_time: datetime) -> bool:
    parsed = parse_formatted_stem(info.path.stem)
    return (
        parsed is not None
        and parsed[0] == capture_time
        and info.path.suffix == target_extension(info.path.suffix)
    )


def _split_extension_collisions(group: _Group) -> list[_Group]:
    # Prefer a member already named exactly as planned, so reruns stay stable.
    ordered = sorted(group.members, key=lambda m: (not _is_exact(m, group.capture_time), _name_key(m)))
    kept: dict[str, CaptureInfo] = {}
    extras: list[_Group] = []
    for member in ordered:
        ext = target_extension(member.path.suffix)
        if ext in kept:
            extras.append(_Group([member], group.capture_time))
        else:
            kept[ext] = member
    return [_Group(sorted(kept.values(), key=_name_key), group.capture_time), *extras]


def _build_groups(captures: Sequence[CaptureInfo]) -> list[_Group]:
    buckets: dict[str, list[CaptureInfo]] = defaultdict(list)
    for info in captures:
        joinable_mov = info.status == "missing_metadata" and _is_mov(info) and info.content_identifier
        if info.status == "resolved" or joinable_mov:
            buckets[info.path.stem.casefold()].append(info)
    groups = []
    for bucket in buckets.values():
        for group in _group_stem_bucket(bucket):
            groups.extend(_split_extension_collisions(group))
    return groups


def _representative(group: _Group) -> CaptureInfo:
    non_movs = [m for m in group.members if not _is_mov(m)]
    return (non_movs or group.members)[0]


def _subsec_fraction(subsec: str | None) -> float:
    return float(f"0.{subsec}") if subsec and subsec.isdigit() else 0.0


def _claim(group: _Group) -> int | None:
    for member in group.members:
        parsed = parse_formatted_stem(member.path.stem)
        if parsed is not None and parsed[0] == group.capture_time:
            return parsed[1]
    return None


def _target_names(group: _Group, seq: int) -> list[str]:
    return [target_name(group.capture_time, seq, m.path.suffix) for m in group.members]


def _assign_slots(
    groups: list[_Group], occupied: set[str], roots: Mapping[Path, Path], destination: Path
) -> dict[int, int]:
    """Map id(group) to its _NN within each capture second.

    roots maps each member directory to the source root its relative path is
    measured from. Among exact claims, a group already in destination wins, so
    a correctly named file there is never displaced by an incoming one.
    """

    def is_free(group: _Group, seq: int) -> bool:
        return all(name.casefold() not in occupied for name in _target_names(group, seq))

    def order(group: _Group) -> tuple:
        rep = _representative(group)
        return (
            _subsec_fraction(rep.subsec),
            _name_key(rep),
            rep.path.relative_to(roots[rep.path.parent]).as_posix(),
            rep.path.as_posix(),
        )

    seqs: dict[int, int] = {}
    by_second: dict[datetime, list[_Group]] = defaultdict(list)
    for group in groups:
        by_second[group.capture_time].append(group)

    for second_groups in by_second.values():
        taken: set[int] = set()
        unclaimed = []
        claim_order = sorted(
            second_groups,
            key=lambda g: (
                not any(_is_exact(m, g.capture_time) for m in g.members),
                g.members[0].path.parent != destination,
                order(g),
            ),
        )
        for group in claim_order:
            claim = _claim(group)
            if claim is not None and claim not in taken and is_free(group, claim):
                seqs[id(group)] = claim
                taken.add(claim)
            else:
                unclaimed.append(group)
        for group in sorted(unclaimed, key=order):
            seq = 0
            while seq in taken or not is_free(group, seq):
                seq += 1
            seqs[id(group)] = seq
            taken.add(seq)
    return seqs


def _single_directory(captures: Sequence[CaptureInfo]) -> Path:
    directories = {info.path.parent for info in captures}
    if len(directories) > 1:
        raise ValueError(f"Captures span several directories: {sorted(map(str, directories))}")
    return directories.pop()


def _plan(
    captures: Sequence[CaptureInfo],
    groups: list[_Group],
    *,
    destination: Path,
    existing_names: Collection[str],
    roots: Mapping[Path, Path],
    transfer: Literal["move", "copy"] | None,
) -> DirectoryPlan:
    planned = {id(m) for g in groups for m in g.members}
    # Names of files being planned in the destination itself are freed by their renames.
    planned_names = {m.path.name.casefold() for g in groups for m in g.members if m.path.parent == destination}
    occupied = {name.casefold() for name in existing_names} - planned_names
    seqs = _assign_slots(groups, occupied, roots, destination)

    operations = []
    for group in groups:
        seq = seqs[id(group)]
        for member in group.members:
            target = destination / target_name(group.capture_time, seq, member.path.suffix)
            if member.path.parent != destination:
                operation = transfer
            else:
                operation = "unchanged" if target.name == member.path.name else "rename"
            operations.append(PlannedOperation(operation, member.path, target, group.capture_time, seq))
    operations.sort(key=lambda op: op.target.name)

    skipped = tuple(
        SkippedFile(info.path, "error" if info.status == "error" else "missing_metadata", info.error)
        for info in captures
        if id(info) not in planned
    )
    return DirectoryPlan(tuple(operations), skipped)


def plan_directory(
    captures: Sequence[CaptureInfo],
    *,
    existing_names: Collection[str],
    source_root: Path | None = None,
) -> DirectoryPlan:
    """Plan in-place renames for the captures of a single directory.

    existing_names lists every entry in the directory; names of files outside
    the plan are never used as targets.
    """
    if not captures:
        return DirectoryPlan((), ())
    directory = _single_directory(captures)
    roots = {directory: source_root if source_root is not None else directory}
    return _plan(
        captures,
        _build_groups(captures),
        destination=directory,
        existing_names=existing_names,
        roots=roots,
        transfer=None,
    )


def plan_consolidation(
    directories: Sequence[tuple[Sequence[CaptureInfo], Path]],
    *,
    destination: Path,
    existing_names: Collection[str],
    transfer: Literal["move", "copy"],
) -> DirectoryPlan:
    """Plan moving or copying every source directory's captures into destination.

    Each entry is one directory's captures and the source root it was scanned
    from. Pairing stays within a directory; _NN slots are shared by all of
    them. existing_names lists destination's entries; files already in
    destination that are planned (destination is also a source) are renamed
    in place, and every other existing name is never a target.
    """
    captures: list[CaptureInfo] = []
    groups: list[_Group] = []
    roots: dict[Path, Path] = {}
    for directory_captures, source_root in directories:
        if not directory_captures:
            continue
        roots[_single_directory(directory_captures)] = source_root
        captures.extend(directory_captures)
        groups.extend(_build_groups(directory_captures))
    return _plan(
        captures, groups, destination=destination, existing_names=existing_names, roots=roots, transfer=transfer
    )
