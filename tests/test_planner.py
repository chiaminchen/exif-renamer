from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from exif_renamer.capture import CaptureInfo
from exif_renamer.media import media_kind
from exif_renamer.duplicates import DuplicateResult
from exif_renamer.planner import SkippedFile, plan_consolidation, plan_directory

D = Path("/photos/trip")
T = datetime(2026, 5, 3, 14, 30, 25)


def cap(name, time=T, *, cid=None, subsec=None, status="resolved", error=None, directory=D):
    path = directory / name
    return CaptureInfo(
        path=path,
        kind=media_kind(path),
        status=status,
        capture_time=time if status == "resolved" else None,
        time_source="metadata" if status == "resolved" else None,
        subsec=subsec,
        content_identifier=cid,
        error=error,
    )


def plan(*captures, extra_names=()):
    names = [c.path.name for c in captures] + list(extra_names)
    return plan_directory(captures, existing_names=names)


def targets(result):
    return {op.source.name: op.target.name for op in result.operations}


# --- grouping ---


def test_raw_and_jpg_share_a_slot():
    result = plan(cap("DSC0100.ARW"), cap("DSC0100.JPG"))
    assert targets(result) == {
        "DSC0100.ARW": "2026-05-03_143025_00.arw",
        "DSC0100.JPG": "2026-05-03_143025_00.jpg",
    }


def test_live_photo_pairs_by_identifier_even_ten_seconds_apart():
    result = plan(
        cap("IMG_0001.HEIC", cid="A"),
        cap("IMG_0001.MOV", T - timedelta(seconds=10), cid="A"),
    )
    assert targets(result) == {
        "IMG_0001.HEIC": "2026-05-03_143025_00.heic",
        "IMG_0001.MOV": "2026-05-03_143025_00.mov",
    }


def test_live_photo_pairs_within_three_seconds_without_identifiers():
    result = plan(cap("IMG_0002.JPG"), cap("IMG_0002.MOV", T - timedelta(seconds=3)))
    assert targets(result)["IMG_0002.MOV"] == "2026-05-03_143025_00.mov"
    mov = next(op for op in result.operations if op.source.name == "IMG_0002.MOV")
    assert mov.capture_time == T


def test_live_photo_pairs_within_window_when_only_one_side_has_identifier():
    result = plan(cap("IMG_0003.HEIC", cid="A"), cap("IMG_0003.MOV", T - timedelta(seconds=2)))
    assert targets(result)["IMG_0003.MOV"] == "2026-05-03_143025_00.mov"


def test_conflicting_identifiers_do_not_pair():
    result = plan(cap("IMG_0004.HEIC", cid="A"), cap("IMG_0004.MOV", T - timedelta(seconds=1), cid="B"))
    assert targets(result)["IMG_0004.MOV"] == "2026-05-03_143024_00.mov"


def test_four_second_gap_does_not_pair():
    result = plan(cap("IMG_0005.HEIC"), cap("IMG_0005.MOV", T - timedelta(seconds=4)))
    assert targets(result)["IMG_0005.MOV"] == "2026-05-03_143021_00.mov"


def test_non_still_does_not_attract_a_mov():
    result = plan(cap("DSC0006.ARW"), cap("DSC0006.MOV", T - timedelta(seconds=1)))
    assert targets(result)["DSC0006.MOV"] == "2026-05-03_143024_00.mov"


def test_missing_metadata_mov_joins_by_identifier():
    result = plan(cap("IMG_0007.HEIC", cid="A"), cap("IMG_0007.MOV", status="missing_metadata", cid="A"))
    assert targets(result)["IMG_0007.MOV"] == "2026-05-03_143025_00.mov"
    assert result.skipped == ()


def test_missing_metadata_mov_without_identifier_is_skipped():
    result = plan(cap("IMG_0008.HEIC"), cap("IMG_0008.MOV", status="missing_metadata"))
    assert "IMG_0008.MOV" not in targets(result)
    assert result.skipped == (SkippedFile(D / "IMG_0008.MOV", "missing_metadata"),)


def test_same_stem_extension_collision_splits():
    # "img_0009.jpeg" sorts before "img_0009.jpg", so the .jpeg keeps the group.
    result = plan(cap("IMG_0009.JPG"), cap("IMG_0009.jpeg"))
    assert targets(result) == {
        "IMG_0009.jpeg": "2026-05-03_143025_00.jpg",
        "IMG_0009.JPG": "2026-05-03_143025_01.jpg",
    }


def test_same_stem_different_seconds_stay_separate():
    result = plan(cap("IMG_0010.JPG"), cap("IMG_0010.ARW", T + timedelta(seconds=5)))
    assert targets(result) == {
        "IMG_0010.JPG": "2026-05-03_143025_00.jpg",
        "IMG_0010.ARW": "2026-05-03_143030_00.arw",
    }


def test_stem_match_is_case_insensitive():
    result = plan(cap("img_0011.arw"), cap("IMG_0011.JPG"))
    assert {op.seq for op in result.operations} == {0}


# --- sequencing ---


def test_distinct_captures_ordered_by_subsec_then_filename():
    result = plan(
        cap("C.jpg", subsec="5"),
        cap("A.jpg", subsec="5"),
        cap("B.jpg", subsec="012"),
    )
    assert targets(result) == {
        "B.jpg": "2026-05-03_143025_00.jpg",
        "A.jpg": "2026-05-03_143025_01.jpg",
        "C.jpg": "2026-05-03_143025_02.jpg",
    }


def test_missing_subsec_sorts_as_zero():
    result = plan(cap("A.jpg", subsec="1"), cap("Z.jpg"))
    assert targets(result)["Z.jpg"] == "2026-05-03_143025_00.jpg"


def test_claimed_slot_is_reserved_and_gaps_fill_first():
    result = plan(cap("2026-05-03_143025_01.jpg"), cap("new1.jpg"), cap("new2.jpg"))
    assert targets(result) == {
        "2026-05-03_143025_01.jpg": "2026-05-03_143025_01.jpg",
        "new1.jpg": "2026-05-03_143025_00.jpg",
        "new2.jpg": "2026-05-03_143025_02.jpg",
    }
    assert {op.source.name: op.operation for op in result.operations}["2026-05-03_143025_01.jpg"] == "unchanged"


def test_case_only_extension_rename_keeps_slot():
    result = plan(cap("2026-05-03_143025_03.JPG"), cap("new.jpg"))
    op = next(op for op in result.operations if op.source.name == "2026-05-03_143025_03.JPG")
    assert (op.operation, op.target.name) == ("rename", "2026-05-03_143025_03.jpg")
    assert targets(result)["new.jpg"] == "2026-05-03_143025_00.jpg"


def test_stale_formatted_name_is_renamed():
    result = plan(cap("2026-05-03_063025_00.mp4"))
    assert targets(result) == {"2026-05-03_063025_00.mp4": "2026-05-03_143025_00.mp4"}


def test_exact_member_keeps_slot_in_extension_collision():
    result = plan(cap("2026-05-03_143025_00.jpg"), cap("2026-05-03_143025_00.jpeg"))
    assert targets(result) == {
        "2026-05-03_143025_00.jpg": "2026-05-03_143025_00.jpg",
        "2026-05-03_143025_00.jpeg": "2026-05-03_143025_01.jpg",
    }


def test_occupied_name_outside_the_plan_is_skipped_over():
    stripped = cap("2026-05-03_143025_00.JPG", status="missing_metadata")
    result = plan(cap("IMG_0012.HEIC"), cap("IMG_0012.JPG"), stripped)
    assert targets(result) == {
        "IMG_0012.HEIC": "2026-05-03_143025_01.heic",
        "IMG_0012.JPG": "2026-05-03_143025_01.jpg",
    }
    assert result.skipped == (SkippedFile(stripped.path, "missing_metadata"),)


def test_unsupported_file_names_count_as_occupied():
    result = plan(cap("a.jpg"), extra_names=["2026-05-03_143025_00.JPG"])
    assert targets(result)["a.jpg"] == "2026-05-03_143025_01.jpg"


def test_skipped_inputs_keep_reason_and_order():
    broken = cap("broken.heic", status="error", error="File format error")
    stripped = cap("line.jpg", status="missing_metadata")
    result = plan(broken, cap("ok.jpg"), stripped)
    assert result.skipped == (
        SkippedFile(broken.path, "error", "File format error"),
        SkippedFile(stripped.path, "missing_metadata"),
    )


def test_mixed_directories_are_rejected():
    with pytest.raises(ValueError, match="several directories"):
        plan_directory([cap("a.jpg"), cap("b.jpg", directory=Path("/other"))], existing_names=[])


def test_empty_input_gives_empty_plan():
    result = plan_directory([], existing_names=["x.txt"])
    assert (result.operations, result.skipped) == ((), ())


def test_operations_sorted_by_target_name():
    result = plan(cap("b.jpg", T + timedelta(seconds=1)), cap("a.jpg"))
    assert [op.target.name for op in result.operations] == sorted(op.target.name for op in result.operations)


def test_hundredth_slot_grows_to_three_digits():
    captures = [cap(f"f{i:03d}.jpg") for i in range(101)]
    result = plan(*captures)
    assert targets(result)["f100.jpg"] == "2026-05-03_143025_100.jpg"


# --- idempotency ---


def test_replanning_renamed_files_changes_nothing():
    captures = [
        cap("IMG_0001.HEIC", cid="A", subsec="5"),
        cap("IMG_0001.MOV", T - timedelta(seconds=2), cid="A"),
        cap("DSC0100.ARW", subsec="1"),
        cap("DSC0100.JPG", subsec="1"),
        cap("IMG_0009.JPG"),
        cap("IMG_0009.jpeg"),
        cap("2026-05-03_143025_03.JPG"),
        cap("other.mp4", T + timedelta(seconds=1)),
    ]
    first = plan(*captures, extra_names=["notes.txt"])
    renamed = {op.source: op.target for op in first.operations}
    second = plan(*[replace(c, path=renamed[c.path]) for c in captures], extra_names=["notes.txt"])

    assert {op.operation for op in second.operations} == {"unchanged"}
    assert sorted(op.target for op in second.operations) == sorted(renamed.values())
    assert len(set(renamed.values())) == len(renamed)


# --- consolidation ---

DEST = Path("/photos/all")
A = Path("/photos/a")
B = Path("/photos/b")


def no_duplicates(destination_files, candidates):
    return DuplicateResult({}, {})


def consolidate(*directories, existing=(), transfer="move"):
    entries = [(captures, root) for captures, root in directories]
    return plan_consolidation(
        entries, destination=DEST, existing_names=existing, transfer=transfer, duplicate_finder=no_duplicates
    )


def moves(result):
    return {(op.source.parent.name, op.source.name): (op.operation, op.target) for op in result.operations}


def test_consolidation_shares_one_slot_space_across_directories():
    result = consolidate(
        ([cap("IMG_2.JPG", directory=B)], B),
        ([cap("IMG_1.JPG", directory=A)], A),
    )
    assert moves(result) == {
        ("a", "IMG_1.JPG"): ("move", DEST / "2026-05-03_143025_00.jpg"),
        ("b", "IMG_2.JPG"): ("move", DEST / "2026-05-03_143025_01.jpg"),
    }


def test_consolidation_orders_same_name_by_relative_then_absolute_path():
    result = consolidate(
        ([cap("IMG_1.JPG", directory=B / "x")], B),
        ([cap("IMG_1.JPG", directory=A / "y")], A),
        ([cap("IMG_1.JPG", directory=A / "x")], A),
    )
    order = [op.source for op in result.operations]
    assert order == [A / "x" / "IMG_1.JPG", B / "x" / "IMG_1.JPG", A / "y" / "IMG_1.JPG"]


def test_consolidation_never_targets_names_in_destination():
    result = consolidate(
        ([cap("IMG_1.JPG", directory=A), cap("IMG_2.JPG", directory=A)], A),
        existing=["2026-05-03_143025_00.jpg", "2026-05-03_143025_01.JPG"],
    )
    assert sorted(op.target.name for op in result.operations) == [
        "2026-05-03_143025_02.jpg",
        "2026-05-03_143025_03.jpg",
    ]


def test_consolidation_formatted_source_keeps_its_slot_when_free():
    result = consolidate(([cap("2026-05-03_143025_04.jpg", directory=A)], A))
    assert moves(result) == {("a", "2026-05-03_143025_04.jpg"): ("move", DEST / "2026-05-03_143025_04.jpg")}


def test_consolidation_formatted_source_moves_on_when_slot_is_taken():
    result = consolidate(
        ([cap("2026-05-03_143025_00.jpg", directory=A)], A),
        existing=["2026-05-03_143025_00.jpg"],
    )
    assert [op.target.name for op in result.operations] == ["2026-05-03_143025_01.jpg"]


def test_consolidation_pairs_only_within_a_directory():
    result = consolidate(
        ([cap("DSC1.ARW", directory=A), cap("DSC1.JPG", directory=A)], A),
        ([cap("DSC1.JPG", directory=B)], B),
    )
    assert moves(result) == {
        ("a", "DSC1.ARW"): ("move", DEST / "2026-05-03_143025_00.arw"),
        ("a", "DSC1.JPG"): ("move", DEST / "2026-05-03_143025_00.jpg"),
        ("b", "DSC1.JPG"): ("move", DEST / "2026-05-03_143025_01.jpg"),
    }


def test_destination_source_files_are_renamed_others_copied():
    result = consolidate(
        ([cap("IMG_9.JPG", directory=DEST), cap("2026-05-03_143026_00.jpg", T + timedelta(seconds=1), directory=DEST)],
         DEST),
        ([cap("IMG_1.JPG", directory=A)], A),
        existing=["IMG_9.JPG", "2026-05-03_143026_00.jpg", "notes.txt"],
        transfer="copy",
    )
    assert moves(result) == {
        ("a", "IMG_1.JPG"): ("copy", DEST / "2026-05-03_143025_00.jpg"),
        ("all", "IMG_9.JPG"): ("rename", DEST / "2026-05-03_143025_01.jpg"),
        ("all", "2026-05-03_143026_00.jpg"): ("unchanged", DEST / "2026-05-03_143026_00.jpg"),
    }


def test_destination_source_rename_frees_its_name_for_others():
    result = consolidate(
        ([cap("2026-05-03_143025_00.jpg", T + timedelta(seconds=5), directory=DEST)], DEST),
        ([cap("IMG_1.JPG", directory=A)], A),
        existing=["2026-05-03_143025_00.jpg"],
    )
    assert moves(result) == {
        ("a", "IMG_1.JPG"): ("move", DEST / "2026-05-03_143025_00.jpg"),
        ("all", "2026-05-03_143025_00.jpg"): ("rename", DEST / "2026-05-03_143030_00.jpg"),
    }


def test_consolidation_reports_skipped_files():
    missing = cap("IMG_1.JPG", status="missing_metadata", directory=A)
    broken = cap("IMG_2.JPG", status="error", error="boom", directory=B)
    result = consolidate(([missing], A), ([broken], B))
    assert result.operations == ()
    assert result.skipped == (
        SkippedFile(A / "IMG_1.JPG", "missing_metadata"),
        SkippedFile(B / "IMG_2.JPG", "error", "boom"),
    )


def test_consolidation_rejects_captures_spanning_directories():
    with pytest.raises(ValueError):
        consolidate(([cap("IMG_1.JPG", directory=A), cap("IMG_2.JPG", directory=B)], A))


def test_destination_file_keeps_its_exact_name_over_an_incoming_one():
    exact = "2026-05-03_143025_00.jpg"
    result = consolidate(
        ([cap(exact, directory=A)], A),
        ([cap(exact, directory=DEST)], DEST),
        existing=[exact],
    )
    assert moves(result) == {
        ("all", exact): ("unchanged", DEST / exact),
        ("a", exact): ("move", DEST / "2026-05-03_143025_01.jpg"),
    }


# --- consolidation duplicates (real files) ---


@pytest.fixture
def fs(tmp_path):
    return tmp_path


def make(directory, name, data=None, time=T, **kwargs):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_bytes(data if data is not None else str(directory / name).encode())
    return cap(name, time, directory=directory, **kwargs)


def dedupe(dest, *directories, dest_files=(), finder=None, transfer="copy"):
    existing = sorted(p.name for p in dest.iterdir()) if dest.exists() else []
    kwargs = {} if finder is None else {"duplicate_finder": finder}
    entries = [(captures, root) for captures, root in directories]
    return plan_consolidation(
        entries, destination=dest, existing_names=existing, transfer=transfer, destination_files=dest_files, **kwargs
    )


def put(directory, name, data):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_bytes(data)
    return directory / name


def named(result):
    return {op.source.relative_to(op.source.parents[1]).as_posix(): op.target.name for op in result.operations}


def test_duplicate_takes_no_slot(fs):
    dest, a = fs / "all", fs / "a"
    old = put(dest, "old.jpg", b"X")
    result = dedupe(dest, ([make(a, "IMG_1.JPG", b"X"), make(a, "IMG_2.JPG")], a), dest_files=[old])

    assert named(result) == {"a/IMG_2.JPG": "2026-05-03_143025_00.jpg"}
    assert result.skipped == (SkippedFile(a / "IMG_1.JPG", "duplicate", str(old)),)


def test_raw_sibling_of_duplicate_takes_the_kept_copys_slot(fs):
    dest, a = fs / "all", fs / "a"
    kept = put(dest, "2026-05-03_143025_03.jpg", b"X")
    result = dedupe(
        dest,
        ([make(a, "DSC1.CR2"), make(a, "DSC1.JPG", b"X"), make(a, "AAA.JPG")], a),
        dest_files=[kept],
    )

    assert named(result) == {"a/DSC1.CR2": "2026-05-03_143025_03.cr2", "a/AAA.JPG": "2026-05-03_143025_00.jpg"}
    assert result.skipped == (SkippedFile(a / "DSC1.JPG", "duplicate", str(kept)),)


def test_raw_sibling_falls_back_when_its_name_at_the_kept_slot_exists(fs):
    dest, a = fs / "all", fs / "a"
    kept = put(dest, "2026-05-03_143025_03.jpg", b"X")
    put(dest, "2026-05-03_143025_03.cr2", b"other raw")
    result = dedupe(dest, ([make(a, "DSC1.CR2"), make(a, "DSC1.JPG", b"X")], a), dest_files=[kept])

    assert named(result) == {"a/DSC1.CR2": "2026-05-03_143025_00.cr2"}


def test_keeper_in_another_second_gives_no_reuse(fs):
    dest, a = fs / "all", fs / "a"
    kept = put(dest, "2026-05-03_143020_03.jpg", b"X")
    result = dedupe(dest, ([make(a, "DSC1.CR2"), make(a, "DSC1.JPG", b"X")], a), dest_files=[kept])

    assert named(result) == {"a/DSC1.CR2": "2026-05-03_143025_00.cr2"}


def test_live_photo_video_keeps_the_duplicate_stills_time_and_slot(fs):
    dest, a = fs / "all", fs / "a"
    kept = put(dest, "2026-05-03_143025_02.heic", b"X")
    result = dedupe(
        dest,
        ([make(a, "IMG_7.HEIC", b"X", cid="A"), make(a, "IMG_7.MOV", time=T - timedelta(seconds=10), cid="A")], a),
        dest_files=[kept],
    )

    assert named(result) == {"a/IMG_7.MOV": "2026-05-03_143025_02.mov"}
    assert result.operations[0].capture_time == T


def test_keeper_among_sources_shares_its_seq_with_the_other_batchs_sibling(fs):
    dest, a, b = fs / "all", fs / "a", fs / "b"
    result = dedupe(
        dest,
        ([make(a, "AAA.JPG"), make(a, "DSC1.JPG", b"X")], a),
        ([make(b, "DSC1.ARW"), make(b, "DSC1.JPG", b"X")], b),
    )

    assert named(result) == {
        "a/AAA.JPG": "2026-05-03_143025_00.jpg",
        "a/DSC1.JPG": "2026-05-03_143025_01.jpg",
        "b/DSC1.ARW": "2026-05-03_143025_01.arw",
    }
    assert result.skipped == (SkippedFile(b / "DSC1.JPG", "duplicate", str(a / "DSC1.JPG")),)


def test_destination_source_keeper_gives_its_planned_seq_not_its_old_name(fs):
    dest, a, b = fs / "all", fs / "a", fs / "b"
    stale = make(dest, "2026-05-03_143024_07.jpg", b"X")
    result = dedupe(
        dest,
        ([stale], dest),
        ([make(a, "0001.JPG")], a),
        ([make(b, "DSC1.ARW"), make(b, "DSC1.JPG", b"X")], b),
        dest_files=[stale.path],
    )

    assert named(result) == {
        "a/0001.JPG": "2026-05-03_143025_00.jpg",
        "all/2026-05-03_143024_07.jpg": "2026-05-03_143025_01.jpg",
        "b/DSC1.ARW": "2026-05-03_143025_01.arw",
    }


def test_destination_source_top_level_files_are_never_skipped(fs):
    dest, a = fs / "all", fs / "a"
    first = make(dest, "IMG_8.JPG", b"X")
    second = make(dest, "IMG_9.JPG", b"X")
    result = dedupe(
        dest,
        ([first, second], dest),
        ([make(a, "IMG_1.JPG", b"X", time=T - timedelta(days=1))], a),
        dest_files=[first.path, second.path],
    )

    assert {op.source for op in result.operations} == {first.path, second.path}
    assert result.skipped == (SkippedFile(a / "IMG_1.JPG", "duplicate", str(first.path)),)


def test_destination_subdirectory_file_identical_to_top_level_is_skipped(fs):
    dest = fs / "all"
    top = make(dest, "2026-05-03_143025_00.jpg", b"X")
    nested = make(dest / "sub", "IMG_1.JPG", b"X")
    result = dedupe(dest, ([top], dest), ([nested], dest), dest_files=[top.path])

    assert [(op.operation, op.source) for op in result.operations] == [("unchanged", top.path)]
    assert result.skipped == (SkippedFile(nested.path, "duplicate", str(top.path)),)


def test_unreadable_pair_member_leaves_its_sibling_at_the_next_free_slot(fs):
    dest, a = fs / "all", fs / "a"
    other = put(dest, "2026-05-03_143025_00.jpg", b"Y")
    raw = make(a, "DSC1.ARW")
    jpg = cap("DSC1.JPG", directory=a)  # never written: stat fails
    result = dedupe(dest, ([raw, jpg], a), dest_files=[other])

    assert named(result) == {"a/DSC1.ARW": "2026-05-03_143025_00.arw"}
    assert result.skipped == (SkippedFile(jpg.path, "error", "No such file or directory"),)


def test_skips_keep_their_own_reasons(fs):
    dest, a = fs / "all", fs / "a"
    kept = put(dest, "x.jpg", b"X")
    missing = make(a, "IMG_1.JPG", status="missing_metadata")
    broken = make(a, "IMG_2.JPG", status="error", error="boom")
    dup = make(a, "IMG_3.JPG", b"X")
    result = dedupe(dest, ([missing, broken, dup], a), dest_files=[kept])

    assert result.operations == ()
    assert result.skipped == (
        SkippedFile(missing.path, "missing_metadata"),
        SkippedFile(broken.path, "error", "boom"),
        SkippedFile(dup.path, "duplicate", str(kept)),
    )


def test_unreadable_destination_file_is_reported_and_stays_planned(fs):
    from exif_renamer.duplicates import find_duplicates, sha256

    dest, a = fs / "all", fs / "a"
    mine = make(dest, "IMG_9.JPG", b"X")
    incoming = make(a, "IMG_1.JPG", b"X")

    def hasher(path):
        if path == mine.path:
            raise PermissionError(13, "Permission denied")
        return sha256(path)

    result = dedupe(
        dest,
        ([mine], dest),
        ([incoming], a),
        dest_files=[mine.path],
        finder=lambda d, c: find_duplicates(d, c, hasher=hasher),
    )

    assert {op.source for op in result.operations} == {mine.path, incoming.path}
    assert result.skipped == ()
    assert result.unreadable == ((mine.path, "Permission denied"),)
