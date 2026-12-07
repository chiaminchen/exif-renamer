import csv
import errno
import os
from datetime import datetime

import pytest

from exif_renamer import cli, executor
from exif_renamer.exiftool import INSTALL_HINT, ExiftoolNotFoundError

NOW = datetime(2026, 12, 6, 9, 5, 7)


def photo(when="2024:05:03 14:30:25"):
    return {"EXIF:DateTimeOriginal": when}


class FakeReader:
    def __init__(self, records):
        self.records = records
        self.calls = []

    def __call__(self, paths):
        self.calls.append(list(paths))
        return {path: self.records.get(path.name, {}) for path in paths}


@pytest.fixture
def media(tmp_path):
    directory = tmp_path / "media"
    directory.mkdir()
    return directory


def write(directory, *names):
    for name in names:
        (directory / name).write_text(name)


def contents(directory):
    return {name: (directory / name).read_text() for name in sorted(os.listdir(directory))}


def run(media, tmp_path, records, **kwargs):
    reader = FakeReader(records)
    code = cli.run([media], reader=reader, log_dir=tmp_path / "logs", now=NOW, **kwargs)
    return code, reader


def test_dry_run_changes_nothing_and_writes_no_log(media, tmp_path, capsys):
    write(media, "IMG_1.JPG")

    code, _ = run(media, tmp_path, {"IMG_1.JPG": photo()}, dry_run=True)

    out = capsys.readouterr().out
    assert code == 0
    assert contents(media) == {"IMG_1.JPG": "IMG_1.JPG"}
    assert not (tmp_path / "logs").exists()
    assert f"[in-place, dry-run] {media / 'IMG_1.JPG'} -> {media / '2024-05-03_143025_00.jpg'}" in out
    assert "Summary: 1 would rename, 0 unchanged" in out
    assert "rename log" not in out


def test_real_run_renames_and_logs(media, tmp_path, capsys):
    write(media, "IMG_1.JPG", "2024-05-03_143026_00.jpg", "notes.txt")
    records = {"IMG_1.JPG": photo(), "2024-05-03_143026_00.jpg": photo("2024:05:03 14:30:26")}

    code, _ = run(media, tmp_path, records)

    out = capsys.readouterr().out
    log_path = tmp_path / "logs" / "20261206-090507.csv"
    assert code == 0
    assert contents(media) == {
        "2024-05-03_143025_00.jpg": "IMG_1.JPG",
        "2024-05-03_143026_00.jpg": "2024-05-03_143026_00.jpg",
        "notes.txt": "notes.txt",
    }
    with log_path.open(newline="") as handle:
        assert list(csv.reader(handle)) == [
            ["operation", "source", "target"],
            ["rename", str(media / "IMG_1.JPG"), str(media / "2024-05-03_143025_00.jpg")],
        ]
    assert f"[in-place] {media / 'IMG_1.JPG'} -> " in out
    assert "Summary: 1 renamed, 1 unchanged, 0 skipped (missing metadata), 1 ignored, 0 errors" in out
    assert f"rename log: {log_path}" in out


def test_real_run_with_nothing_to_do_still_writes_log(media, tmp_path, capsys):
    code, reader = run(media, tmp_path, {})

    assert code == 0
    assert reader.calls == []
    assert (tmp_path / "logs" / "20261206-090507.csv").read_text().strip() == "operation,source,target"


def test_flags_reach_capture_resolution(media, tmp_path, monkeypatch):
    seen = {}

    def fake_resolve(paths, **kwargs):
        seen.update(kwargs)
        return []

    monkeypatch.setattr(cli, "resolve_captures", fake_resolve)
    cli.run([media], reader=FakeReader({}), log_dir=tmp_path / "logs", now=NOW, dry_run=True,
            assume_video_local=True, fallback_mtime=True)

    assert seen["assume_video_local"] is True
    assert seen["fallback_mtime"] is True


def test_fallback_mtime_renames_file_without_metadata(media, tmp_path):
    write(media, "LINE_1.jpg")
    stamp = datetime(2023, 1, 2, 3, 4, 5).timestamp()
    os.utime(media / "LINE_1.jpg", (stamp, stamp))

    code, _ = run(media, tmp_path, {}, fallback_mtime=True)

    assert code == 0
    assert list(contents(media)) == ["2023-01-02_030405_00.jpg"]


def test_missing_metadata_is_skipped_with_exit_zero(media, tmp_path, capsys):
    write(media, "IMG_1.JPG")

    code, _ = run(media, tmp_path, {})

    out = capsys.readouterr().out
    assert code == 0
    assert contents(media) == {"IMG_1.JPG": "IMG_1.JPG"}
    assert f"skipped (missing metadata): {media / 'IMG_1.JPG'}" in out
    assert "1 skipped (missing metadata)" in out


def test_read_error_exits_one(media, tmp_path, capsys):
    write(media, "bad.jpg")

    code, _ = run(media, tmp_path, {"bad.jpg": {"Error": "File format error"}})

    captured = capsys.readouterr()
    assert code == 1
    assert f"error: {media / 'bad.jpg'}: File format error" in captured.err
    assert "1 errors" in captured.out


def test_rename_failure_exits_one(media, tmp_path, capsys, monkeypatch):
    write(media, "IMG_1.JPG")

    def refuse(src, dst):
        raise OSError("read-only volume")

    monkeypatch.setattr(os, "rename", refuse)
    code, _ = run(media, tmp_path, {"IMG_1.JPG": photo()})

    assert code == 1
    assert "read-only volume" in capsys.readouterr().err
    assert contents(media) == {"IMG_1.JPG": "IMG_1.JPG"}


def test_log_failure_after_rename_exits_one_and_keeps_file(media, tmp_path, capsys, monkeypatch):
    write(media, "IMG_1.JPG")
    real_write = cli.RenameLog._write
    calls = []

    def fail_after_header(self, row):
        calls.append(row)
        if len(calls) > 1:
            raise OSError("disk full")
        real_write(self, row)

    monkeypatch.setattr(cli.RenameLog, "_write", fail_after_header)
    code, _ = run(media, tmp_path, {"IMG_1.JPG": photo()})

    captured = capsys.readouterr()
    assert code == 1
    assert contents(media) == {"2024-05-03_143025_00.jpg": "IMG_1.JPG"}
    assert f"[in-place] {media / 'IMG_1.JPG'} -> {media / '2024-05-03_143025_00.jpg'}" in captured.out
    assert "renamed, but not logged" in captured.err
    assert "Summary: 1 renamed, 0 unchanged, 0 skipped (missing metadata), 0 ignored, 1 errors" in captured.out


def test_missing_exiftool_exits_one_with_hint(media, tmp_path, capsys, monkeypatch):
    def missing():
        raise ExiftoolNotFoundError()

    monkeypatch.setattr(cli, "ensure_exiftool", missing)
    code = cli.run([media], log_dir=tmp_path / "logs", now=NOW)

    assert code == 1
    assert INSTALL_HINT in capsys.readouterr().err
    assert not (tmp_path / "logs").exists()


def test_unwritable_log_dir_aborts_before_renaming(media, tmp_path, capsys):
    write(media, "IMG_1.JPG")
    (tmp_path / "logs").write_text("a file, not a directory")

    code, _ = run(media, tmp_path, {"IMG_1.JPG": photo()})

    assert code == 1
    assert "Cannot create rename log" in capsys.readouterr().err
    assert contents(media) == {"IMG_1.JPG": "IMG_1.JPG"}


def test_sidecar_is_reported_and_left_untouched(media, tmp_path, capsys):
    write(media, "IMG_1.HEIC", "IMG_1.AAE")

    code, _ = run(media, tmp_path, {"IMG_1.HEIC": photo()})

    out = capsys.readouterr().out
    assert code == 0
    assert (media / "IMG_1.AAE").read_text() == "IMG_1.AAE"
    assert f"sidecar not renamed: {media / 'IMG_1.AAE'} (media: {media / 'IMG_1.HEIC'})" in out


def test_main_rejects_missing_directory(tmp_path):
    with pytest.raises(SystemExit) as exc:
        cli.main([str(tmp_path / "nope")])
    assert exc.value.code == 2


@pytest.mark.parametrize("kind", ["missing", "file", "library"])
def test_main_rejects_an_invalid_second_source_before_touching_the_first(media, tmp_path, monkeypatch, capsys, kind):
    write(media, "IMG_1.JPG")
    if kind == "missing":
        bad, message = tmp_path / "nope", f"not a directory: {tmp_path / 'nope'}"
    elif kind == "file":
        bad, message = media / "IMG_1.JPG", f"not a directory: {media / 'IMG_1.JPG'}"
    else:
        bad = tmp_path / "Photos Library.photoslibrary"
        bad.mkdir()
        message = f"refusing to rename inside application library: {bad}"
    monkeypatch.setattr(cli, "run", lambda *a, **k: pytest.fail("run must not be called"))

    with pytest.raises(SystemExit) as exc:
        cli.main([str(media), str(bad)])

    assert exc.value.code == 2
    assert message in capsys.readouterr().err
    assert contents(media) == {"IMG_1.JPG": "IMG_1.JPG"}


def test_main_passes_every_source_resolved(tmp_path, monkeypatch):
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "b")
    seen = {}
    monkeypatch.setattr(cli, "run", lambda directories, **kwargs: seen.update(directories=directories) or 0)

    assert cli.main([str(tmp_path / "a" / ".." / "a"), str(tmp_path / "link")]) == 0
    assert seen["directories"] == [tmp_path / "a", tmp_path / "b"]


def test_main_runs_with_parsed_flags(media, monkeypatch):
    seen = {}

    def fake_run(directories, **kwargs):
        seen.update(kwargs, directories=directories)
        return 0

    monkeypatch.setattr(cli, "run", fake_run)

    assert cli.main([str(media), "--dry-run", "--fallback-mtime"]) == 0
    assert seen == {
        "directories": [media],
        "output": None,
        "copy": False,
        "recursive": False,
        "dry_run": True,
        "assume_video_local": False,
        "fallback_mtime": True,
    }


def test_main_parses_recursive_flag(media, monkeypatch):
    seen = {}
    monkeypatch.setattr(cli, "run", lambda directories, **kwargs: seen.update(kwargs) or 0)

    assert cli.main(["-r", str(media)]) == 0
    assert seen["recursive"] is True
    assert cli.main(["--recursive", str(media)]) == 0


@pytest.mark.parametrize("flags", [[], ["-r"]])
@pytest.mark.parametrize("inside", [False, True])
def test_main_refuses_library_targets(tmp_path, monkeypatch, capsys, flags, inside):
    library = tmp_path / "Photos Library.photoslibrary"
    (library / "originals").mkdir(parents=True)
    target = library / "originals" if inside else library
    monkeypatch.setattr(cli, "run", lambda *a, **k: pytest.fail("run must not be called"))

    with pytest.raises(SystemExit) as exc:
        cli.main([*flags, str(target)])

    assert exc.value.code == 2
    assert f"refusing to rename inside application library: {library.resolve()}" in capsys.readouterr().err


@pytest.fixture
def tree(media):
    (media / "sub").mkdir()
    write(media, "IMG_1.JPG")
    write(media / "sub", "IMG_2.JPG")
    return media


TREE_RECORDS = {"IMG_1.JPG": photo(), "IMG_2.JPG": photo()}


def test_recursive_renames_each_directory_with_its_own_slots(tree, tmp_path, capsys):
    code, reader = run(tree, tmp_path, TREE_RECORDS, recursive=True)

    out = capsys.readouterr().out
    assert code == 0
    assert len(reader.calls) == 1
    assert (tree / "2024-05-03_143025_00.jpg").read_text() == "IMG_1.JPG"
    assert (tree / "sub" / "2024-05-03_143025_00.jpg").read_text() == "IMG_2.JPG"
    assert "Summary: 2 renamed, 0 unchanged" in out
    with (tmp_path / "logs" / "20261206-090507.csv").open(newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[1:] == [
        ["rename", str(tree / "IMG_1.JPG"), str(tree / "2024-05-03_143025_00.jpg")],
        ["rename", str(tree / "sub" / "IMG_2.JPG"), str(tree / "sub" / "2024-05-03_143025_00.jpg")],
    ]


def test_without_recursive_subdirectories_are_untouched(tree, tmp_path, capsys):
    code, _ = run(tree, tmp_path, TREE_RECORDS)

    assert code == 0
    assert (tree / "sub" / "IMG_2.JPG").read_text() == "IMG_2.JPG"
    assert "Summary: 1 renamed" in capsys.readouterr().out


def test_recursive_dry_run_changes_nothing(tree, tmp_path, capsys):
    code, _ = run(tree, tmp_path, TREE_RECORDS, recursive=True, dry_run=True)

    out = capsys.readouterr().out
    assert code == 0
    assert (tree / "IMG_1.JPG").exists() and (tree / "sub" / "IMG_2.JPG").exists()
    assert not (tmp_path / "logs").exists()
    assert f"[in-place, dry-run] {tree / 'sub' / 'IMG_2.JPG'} -> {tree / 'sub' / '2024-05-03_143025_00.jpg'}" in out
    assert "Summary: 2 would rename" in out


def test_hidden_and_appledouble_files_are_untouched_and_ignored(media, tmp_path, capsys):
    write(media, "IMG_1.JPG", "._IMG_1.JPG", ".hidden.jpg")

    code, reader = run(media, tmp_path, {"IMG_1.JPG": photo()})

    assert code == 0
    assert reader.calls == [[media / "IMG_1.JPG"]]
    assert (media / "._IMG_1.JPG").read_text() == "._IMG_1.JPG"
    assert (media / ".hidden.jpg").read_text() == ".hidden.jpg"
    assert "0 skipped (missing metadata), 2 ignored, 0 errors" in capsys.readouterr().out


def test_recursive_skips_library_packages(tree, tmp_path, capsys):
    originals = tree / "Photos Library.photoslibrary" / "originals"
    originals.mkdir(parents=True)
    write(originals, "IMG_3.JPG")

    code, reader = run(tree, tmp_path, TREE_RECORDS | {"IMG_3.JPG": photo()}, recursive=True)

    out = capsys.readouterr().out
    assert code == 0
    assert originals / "IMG_3.JPG" not in reader.calls[0]
    assert contents(originals) == {"IMG_3.JPG": "IMG_3.JPG"}
    assert f"skipped (library): {tree / 'Photos Library.photoslibrary'}" in out


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_unreadable_subdirectory_exits_one_but_others_are_renamed(tree, tmp_path, capsys):
    locked = tree / "locked"
    locked.mkdir()
    write(locked, "IMG_9.JPG")
    locked.chmod(0o000)
    try:
        code, _ = run(tree, tmp_path, TREE_RECORDS, recursive=True)
    finally:
        locked.chmod(0o755)

    captured = capsys.readouterr()
    assert code == 1
    assert f"error: {locked}: " in captured.err
    assert (tree / "sub" / "2024-05-03_143025_00.jpg").read_text() == "IMG_2.JPG"
    assert (locked / "IMG_9.JPG").exists()
    assert "Summary: 2 renamed, 0 unchanged, 0 skipped (missing metadata), 0 ignored, 1 errors" in captured.out


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_unreadable_root_exits_one_and_touches_nothing(media, tmp_path, capsys):
    write(media, "IMG_1.JPG")
    media.chmod(0o000)
    try:
        code, reader = run(media, tmp_path, {"IMG_1.JPG": photo()}, recursive=True)
    finally:
        media.chmod(0o755)

    captured = capsys.readouterr()
    assert code == 1
    assert f"error: {media}: " in captured.err
    assert reader.calls == []
    assert "Summary: 0 renamed, 0 unchanged, 0 skipped (missing metadata), 0 ignored, 1 errors" in captured.out
    assert contents(media) == {"IMG_1.JPG": "IMG_1.JPG"}
    log_path = tmp_path / "logs" / "20261206-090507.csv"
    assert log_path.read_text().strip() == "operation,source,target"
    assert f"rename log: {log_path}" in captured.out


@pytest.fixture
def two_sources(tmp_path):
    day1, day2 = tmp_path / "day1", tmp_path / "day2"
    day1.mkdir()
    day2.mkdir()
    write(day1, "IMG_1.JPG")
    write(day2, "IMG_2.JPG")
    return day1, day2


def test_two_sources_are_renamed_in_place_with_their_own_slots(two_sources, tmp_path, capsys):
    day1, day2 = two_sources
    reader = FakeReader(TREE_RECORDS)

    code = cli.run([day2, day1], reader=reader, log_dir=tmp_path / "logs", now=NOW)

    out = capsys.readouterr().out
    assert code == 0
    assert len(reader.calls) == 1
    assert contents(day1) == {"2024-05-03_143025_00.jpg": "IMG_1.JPG"}
    assert contents(day2) == {"2024-05-03_143025_00.jpg": "IMG_2.JPG"}
    assert out.count("Summary: ") == 1
    assert "Summary: 2 renamed, 0 unchanged" in out
    with (tmp_path / "logs" / "20261206-090507.csv").open(newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[1:] == [
        ["rename", str(day1 / "IMG_1.JPG"), str(day1 / "2024-05-03_143025_00.jpg")],
        ["rename", str(day2 / "IMG_2.JPG"), str(day2 / "2024-05-03_143025_00.jpg")],
    ]


def test_same_source_twice_renames_each_file_once(two_sources, tmp_path, capsys):
    day1, _ = two_sources
    (tmp_path / "alias").symlink_to(day1)
    reader = FakeReader(TREE_RECORDS)

    code = cli.run([day1, tmp_path / "alias", day1], reader=reader, log_dir=tmp_path / "logs", now=NOW)

    out = capsys.readouterr().out
    assert code == 0
    assert reader.calls == [[day1 / "IMG_1.JPG"]]
    assert contents(day1) == {"2024-05-03_143025_00.jpg": "IMG_1.JPG"}
    assert "Summary: 1 renamed, 0 unchanged, 0 skipped (missing metadata), 0 ignored, 0 errors" in out


def test_nested_source_under_recursive_is_renamed_once(tree, tmp_path, capsys):
    reader = FakeReader(TREE_RECORDS)

    code = cli.run([tree / "sub", tree], recursive=True, reader=reader, log_dir=tmp_path / "logs", now=NOW)

    assert code == 0
    assert reader.calls == [[tree / "IMG_1.JPG", tree / "sub" / "IMG_2.JPG"]]
    assert contents(tree / "sub") == {"2024-05-03_143025_00.jpg": "IMG_2.JPG"}
    assert "Summary: 2 renamed, 0 unchanged, 0 skipped (missing metadata), 0 ignored, 0 errors" in capsys.readouterr().out


def test_descendant_given_shorter_than_its_ancestor_alias_is_renamed_once(tree, tmp_path, capsys, firmlink_of):
    ancestor = firmlink_of(tree)
    reader = FakeReader(TREE_RECORDS)

    code = cli.run([ancestor, tree / "sub"], recursive=True, reader=reader, log_dir=tmp_path / "logs", now=NOW)

    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert len(reader.calls[0]) == 2
    assert contents(tree / "sub") == {"2024-05-03_143025_00.jpg": "IMG_2.JPG"}
    assert "Summary: 2 renamed, 0 unchanged, 0 skipped (missing metadata), 0 ignored, 0 errors" in captured.out


# --- consolidation ---

T2 = "2024:05:03 14:30:26"


@pytest.fixture
def sources(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    write(a, "IMG_1.JPG", "notes.txt")
    write(b, "IMG_2.JPG")
    return a, b


RECORDS = {"IMG_1.JPG": photo(), "IMG_2.JPG": photo(), "IMG_3.JPG": photo(T2)}


def consolidate(directories, tmp_path, output, **kwargs):
    return cli.run(directories, output=output, reader=FakeReader(RECORDS), log_dir=tmp_path / "logs", now=NOW, **kwargs)


def log_rows(tmp_path):
    with (tmp_path / "logs" / "20261206-090507.csv").open(newline="", encoding="utf-8") as handle:
        return list(csv.reader(handle))[1:]


def test_sources_move_into_new_destination_with_one_slot_space(sources, tmp_path, capsys):
    a, b = sources
    dest = tmp_path / "out" / "all"

    code = consolidate([a, b], tmp_path, dest)

    out = capsys.readouterr().out
    assert code == 0
    assert contents(dest) == {"2024-05-03_143025_00.jpg": "IMG_1.JPG", "2024-05-03_143025_01.jpg": "IMG_2.JPG"}
    assert contents(a) == {"notes.txt": "notes.txt"}
    assert b.is_dir() and contents(b) == {}
    assert f"[move] {a / 'IMG_1.JPG'} -> {dest / '2024-05-03_143025_00.jpg'}" in out
    assert (
        "Summary: 2 moved, 0 renamed, 0 unchanged, 0 skipped (missing metadata), 0 skipped (duplicate), "
        "1 ignored, 0 errors" in out
    )
    assert log_rows(tmp_path) == [
        ["move", str(a / "IMG_1.JPG"), str(dest / "2024-05-03_143025_00.jpg")],
        ["move", str(b / "IMG_2.JPG"), str(dest / "2024-05-03_143025_01.jpg")],
    ]


def test_copy_leaves_sources_intact(sources, tmp_path, capsys):
    a, b = sources
    dest = tmp_path / "all"

    code = consolidate([a, b], tmp_path, dest, copy=True)

    out = capsys.readouterr().out
    assert code == 0
    assert contents(a) == {"IMG_1.JPG": "IMG_1.JPG", "notes.txt": "notes.txt"}
    assert contents(b) == {"IMG_2.JPG": "IMG_2.JPG"}
    assert sorted(contents(dest)) == ["2024-05-03_143025_00.jpg", "2024-05-03_143025_01.jpg"]
    assert "Summary: 2 copied, 0 renamed" in out
    assert [row[0] for row in log_rows(tmp_path)] == ["copy", "copy"]


def test_dry_run_creates_no_destination_and_no_log(sources, tmp_path, capsys):
    a, b = sources
    dest = tmp_path / "all"

    code = consolidate([a, b], tmp_path, dest, dry_run=True)

    out = capsys.readouterr().out
    assert code == 0
    assert not dest.exists() and not (tmp_path / "logs").exists()
    assert f"[move, dry-run] {b / 'IMG_2.JPG'} -> {dest / '2024-05-03_143025_01.jpg'}" in out
    assert "Summary: 2 would move, 0 would rename, 0 unchanged" in out


def test_existing_destination_files_are_untouched_and_their_names_skipped(sources, tmp_path, capsys):
    a, b = sources
    dest = tmp_path / "all"
    dest.mkdir()
    write(dest, "2024-05-03_143025_00.jpg")
    (dest / "IMG_1.JPG").write_text("an older IMG_1.JPG")

    code = consolidate([a, b], tmp_path, dest)

    assert code == 0
    assert contents(dest) == {
        "2024-05-03_143025_00.jpg": "2024-05-03_143025_00.jpg",
        "IMG_1.JPG": "an older IMG_1.JPG",
        "2024-05-03_143025_01.jpg": "IMG_1.JPG",
        "2024-05-03_143025_02.jpg": "IMG_2.JPG",
    }
    assert "1 ignored" in capsys.readouterr().out  # notes.txt in a; destination files are not counted


def test_destination_equal_to_a_source_renames_its_top_level_in_place(sources, tmp_path, capsys):
    a, b = sources
    write(b, "IMG_3.JPG")

    code = consolidate([a, b], tmp_path, tmp_path / "x" / ".." / "b")

    out = capsys.readouterr().out
    assert code == 0
    assert contents(b) == {
        "2024-05-03_143025_00.jpg": "IMG_1.JPG",
        "2024-05-03_143025_01.jpg": "IMG_2.JPG",
        "2024-05-03_143026_00.jpg": "IMG_3.JPG",
    }
    assert f"[in-place] {b / 'IMG_2.JPG'} -> {b / '2024-05-03_143025_01.jpg'}" in out
    assert "Summary: 1 moved, 2 renamed, 0 unchanged" in out
    assert sorted(row[0] for row in log_rows(tmp_path)) == ["move", "rename", "rename"]


def test_destination_inside_recursive_source_is_not_scanned(sources, tmp_path, capsys):
    a, _ = sources
    dest = a / "all"
    dest.mkdir()
    write(dest, "IMG_2.JPG")

    code = consolidate([a], tmp_path, dest, recursive=True)

    assert code == 0
    assert contents(dest) == {"IMG_2.JPG": "IMG_2.JPG", "2024-05-03_143025_00.jpg": "IMG_1.JPG"}
    assert "Summary: 1 moved, 0 renamed" in capsys.readouterr().out


@pytest.mark.parametrize(
    "extra, message",
    [
        (["--copy"], "--copy requires -o/--output"),
        (["-o", "{file}"], "output is not a directory: {file}"),
        (["-o", "{lib}/all"], "refusing to rename inside application library: {lib}"),
    ],
)
def test_invalid_output_options_exit_two(sources, tmp_path, capsys, extra, message):
    a, _ = sources
    file, lib = a / "notes.txt", tmp_path / "Photos.photoslibrary"
    lib.mkdir()
    args = [str(a), *(arg.format(file=file, lib=lib) for arg in extra)]

    with pytest.raises(SystemExit) as exit_info:
        cli.main(args)

    assert exit_info.value.code == 2
    assert message.format(file=file, lib=lib) in capsys.readouterr().err
    assert contents(a) == {"IMG_1.JPG": "IMG_1.JPG", "notes.txt": "notes.txt"}


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_uncreatable_destination_exits_one_with_nothing_moved(sources, tmp_path, capsys):
    a, b = sources
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        code = consolidate([a, b], tmp_path, locked / "all")
    finally:
        locked.chmod(0o700)

    assert code == 1
    assert "error: cannot create output directory" in capsys.readouterr().err
    assert "IMG_1.JPG" in contents(a) and "IMG_2.JPG" in contents(b)
    assert not (tmp_path / "logs").exists()


def test_fatal_transfer_error_exits_one_and_reports_not_attempted(sources, tmp_path, capsys, monkeypatch):
    a, b = sources

    def full(reader, writer):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(executor, "_write_synced", full)

    code = consolidate([a, b], tmp_path, tmp_path / "all", copy=True)

    err = capsys.readouterr().err
    assert code == 1
    assert "No space left on device" in err
    assert "error: stopped after fatal I/O error; 1 transfers not attempted" in err
    assert contents(tmp_path / "all") == {}


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_unlistable_destination_exits_one_with_nothing_moved(sources, tmp_path, capsys):
    a, b = sources
    dest = tmp_path / "all"
    dest.mkdir()
    dest.chmod(0o300)
    try:
        code = consolidate([a, b], tmp_path, dest)
    finally:
        dest.chmod(0o700)

    assert code == 1
    assert f"error: {dest}: Permission denied" in capsys.readouterr().err
    assert contents(a) == {"IMG_1.JPG": "IMG_1.JPG", "notes.txt": "notes.txt"}
    assert contents(b) == {"IMG_2.JPG": "IMG_2.JPG"}
    assert contents(dest) == {}
    assert not (tmp_path / "logs").exists()


@pytest.mark.parametrize("given", ["alias_output", "alias_source_first"])
def test_destination_spelled_by_firmlink_keeps_exact_name(tmp_path, capsys, firmlink_of, given):
    a, other = tmp_path / "a", tmp_path / "other"
    a.mkdir()
    other.mkdir()
    write(a, "2024-05-03_143025_00.jpg")
    write(other, "IMG_1.JPG")
    alias = firmlink_of(a)
    directories = [alias, a, other] if given == "alias_source_first" else [a, other]
    output = a if given == "alias_source_first" else alias
    records = {"2024-05-03_143025_00.jpg": photo(), "IMG_1.JPG": photo()}

    code = cli.run(directories, output=output, reader=FakeReader(records), log_dir=tmp_path / "logs", now=NOW)

    out = capsys.readouterr().out
    assert code == 0
    assert contents(a) == {"2024-05-03_143025_00.jpg": "2024-05-03_143025_00.jpg", "2024-05-03_143025_01.jpg": "IMG_1.JPG"}
    assert "Summary: 1 moved, 0 renamed, 1 unchanged" in out


# --- consolidation duplicates ---


def test_copy_skips_source_identical_to_a_destination_file(sources, tmp_path, capsys):
    a, b = sources
    dest = tmp_path / "all"
    dest.mkdir()
    (dest / "kept.jpg").write_text("IMG_1.JPG")

    code = consolidate([a, b], tmp_path, dest, copy=True)

    out = capsys.readouterr().out
    assert code == 0
    assert contents(a) == {"IMG_1.JPG": "IMG_1.JPG", "notes.txt": "notes.txt"}
    assert contents(dest) == {"kept.jpg": "IMG_1.JPG", "2024-05-03_143025_00.jpg": "IMG_2.JPG"}
    assert f"skipped (duplicate): {a / 'IMG_1.JPG'} (same as {dest / 'kept.jpg'})" in out
    assert (
        "Summary: 1 copied, 0 renamed, 0 unchanged, 0 skipped (missing metadata), 1 skipped (duplicate), "
        "1 ignored, 0 errors" in out
    )
    assert log_rows(tmp_path) == [["copy", str(b / "IMG_2.JPG"), str(dest / "2024-05-03_143025_00.jpg")]]


def test_move_keeps_the_earlier_of_two_identical_sources(sources, tmp_path, capsys):
    a, b = sources
    (b / "IMG_3.JPG").write_text("IMG_2.JPG")  # same bytes as IMG_2.JPG, one second later
    dest = tmp_path / "all"

    code = consolidate([a, b], tmp_path, dest)

    out = capsys.readouterr().out
    assert code == 0
    assert contents(b) == {"IMG_3.JPG": "IMG_2.JPG"}
    assert contents(dest) == {"2024-05-03_143025_00.jpg": "IMG_1.JPG", "2024-05-03_143025_01.jpg": "IMG_2.JPG"}
    assert f"skipped (duplicate): {b / 'IMG_3.JPG'} (same as {b / 'IMG_2.JPG'})" in out
    assert "0 skipped (missing metadata), 1 skipped (duplicate)" in out
    assert len(log_rows(tmp_path)) == 2


def test_dry_run_reports_duplicates_without_touching_files(sources, tmp_path, capsys):
    a, b = sources
    dest = tmp_path / "all"
    dest.mkdir()
    (dest / "kept.jpg").write_text("IMG_2.JPG")

    code = consolidate([a, b], tmp_path, dest, dry_run=True)

    out = capsys.readouterr().out
    assert code == 0
    assert contents(b) == {"IMG_2.JPG": "IMG_2.JPG"}
    assert contents(dest) == {"kept.jpg": "IMG_2.JPG"}
    assert not (tmp_path / "logs").exists()
    assert f"skipped (duplicate): {b / 'IMG_2.JPG'} (same as {dest / 'kept.jpg'})" in out
    assert "Summary: 1 would move, 0 would rename, 0 unchanged, 0 skipped (missing metadata), 1 skipped (duplicate)" in out


def test_in_place_never_skips_identical_files(media, tmp_path, capsys):
    (media / "IMG_1.JPG").write_text("same")
    (media / "IMG_2.JPG").write_text("same")

    code, _ = run(media, tmp_path, {"IMG_1.JPG": photo(), "IMG_2.JPG": photo()})

    out = capsys.readouterr().out
    assert code == 0
    assert sorted(contents(media)) == ["2024-05-03_143025_00.jpg", "2024-05-03_143025_01.jpg"]
    assert "duplicate" not in out
    assert "Summary: 2 renamed, 0 unchanged, 0 skipped (missing metadata), 0 ignored, 0 errors" in out


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads unreadable files")
def test_unreadable_destination_file_is_an_error_but_the_run_continues(sources, tmp_path, capsys):
    a, b = sources
    dest = tmp_path / "all"
    dest.mkdir()
    locked = dest / "kept.jpg"
    locked.write_text("IMG_1.JPG")
    locked.chmod(0)
    try:
        code = consolidate([a, b], tmp_path, dest, copy=True)
    finally:
        locked.chmod(0o644)

    captured = capsys.readouterr()
    assert code == 1
    assert f"error: {locked}: Permission denied" in captured.err
    assert sorted(contents(dest)) == ["2024-05-03_143025_00.jpg", "2024-05-03_143025_01.jpg", "kept.jpg"]
    assert "0 skipped (duplicate), 1 ignored, 1 errors" in captured.out
