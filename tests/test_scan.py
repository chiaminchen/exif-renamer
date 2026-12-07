import os
from pathlib import Path

import pytest

from exif_renamer.scan import (
    ScanError,
    SidecarWarning,
    library_containing,
    match_sidecars,
    scan_directory,
    scan_sources,
    scan_tree,
)

needs_permissions = pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")


def touch(directory, *names):
    for name in names:
        (directory / name).write_bytes(name.encode())


def test_scan_splits_media_sidecars_and_ignored(tmp_path):
    touch(tmp_path, "IMG_1.HEIC", "b.mov", "IMG_1.AAE", "x.XMP", "notes.txt", ".DS_Store")
    (tmp_path / "sub").mkdir()

    scan = scan_directory(tmp_path)

    assert scan.media == (tmp_path / "IMG_1.HEIC", tmp_path / "b.mov")
    assert scan.sidecars == (tmp_path / "IMG_1.AAE", tmp_path / "x.XMP")
    assert scan.ignored == 2
    assert set(scan.existing_names) == {
        "IMG_1.HEIC", "b.mov", "IMG_1.AAE", "x.XMP", "notes.txt", ".DS_Store", "sub"
    }


def test_symlink_to_media_is_ignored_not_media(tmp_path):
    touch(tmp_path, "real.jpg")
    (tmp_path / "link.jpg").symlink_to(tmp_path / "real.jpg")
    (tmp_path / "broken.jpg").symlink_to(tmp_path / "missing.jpg")

    scan = scan_directory(tmp_path)

    assert scan.media == (tmp_path / "real.jpg",)
    assert scan.ignored == 2
    assert "link.jpg" in scan.existing_names


def test_symlink_to_directory_is_ignored(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sublink").symlink_to(tmp_path / "sub")

    assert scan_directory(tmp_path).ignored == 1


def test_empty_directory(tmp_path):
    scan = scan_directory(tmp_path)
    assert (scan.media, scan.sidecars, scan.existing_names, scan.ignored) == ((), (), (), 0)
    assert scan.directory == tmp_path


def test_hidden_and_appledouble_files_are_ignored_but_keep_their_names(tmp_path):
    touch(tmp_path, ".hidden.jpg", "._IMG_1.JPG", "._IMG_1.AAE", ".IMG_1.xmp", "IMG_1.JPG")

    scan = scan_directory(tmp_path)

    assert scan.media == (tmp_path / "IMG_1.JPG",)
    assert scan.sidecars == ()
    assert scan.ignored == 4
    assert set(scan.existing_names) == {".hidden.jpg", "._IMG_1.JPG", "._IMG_1.AAE", ".IMG_1.xmp", "IMG_1.JPG"}


def make_tree(root):
    for sub in ("b", "a", "a/deep", ".hidden", "Photos Library.photoslibrary/originals", "Old.APLIBRARY"):
        (root / sub).mkdir(parents=True)
    touch(root, "top.jpg")
    touch(root / "a", "a.jpg")
    touch(root / "a" / "deep", "d.jpg")
    touch(root / "b", "b.jpg")
    touch(root / ".hidden", "h.jpg")
    touch(root / "Photos Library.photoslibrary" / "originals", "p.heic")
    touch(root / "Old.APLIBRARY", "o.jpg")
    (root / "link").symlink_to(root / "b")


def test_recursive_scan_visits_real_subdirectories_in_sorted_order(tmp_path):
    make_tree(tmp_path)

    tree = scan_tree(tmp_path, recursive=True)

    assert [scan.directory for scan in tree.scans] == [
        tmp_path, tmp_path / "a", tmp_path / "a" / "deep", tmp_path / "b"
    ]
    assert [m for scan in tree.scans for m in scan.media] == [
        tmp_path / "top.jpg", tmp_path / "a" / "a.jpg", tmp_path / "a" / "deep" / "d.jpg", tmp_path / "b" / "b.jpg"
    ]
    assert tree.scans[0].ignored == 1  # the directory symlink
    assert tree.errors == ()


def test_recursive_scan_skips_library_packages(tmp_path):
    make_tree(tmp_path)

    tree = scan_tree(tmp_path, recursive=True)

    assert tree.libraries == (tmp_path / "Old.APLIBRARY", tmp_path / "Photos Library.photoslibrary")
    media = [m for scan in tree.scans for m in scan.media]
    assert all(m.suffix != ".heic" and m.name != "o.jpg" for m in media)


def test_recursive_scan_lists_each_directory_once(tmp_path, monkeypatch):
    make_tree(tmp_path)
    calls = []
    real_scandir = os.scandir

    def counting_scandir(path):
        calls.append(Path(path))
        return real_scandir(path)

    monkeypatch.setattr("exif_renamer.scan.os.scandir", counting_scandir)

    tree = scan_tree(tmp_path, recursive=True)

    assert sorted(calls) == sorted(scan.directory for scan in tree.scans)
    assert len(calls) == len(set(calls)) == 4


def test_non_recursive_scan_covers_only_the_root(tmp_path):
    make_tree(tmp_path)

    tree = scan_tree(tmp_path, recursive=False)

    assert [scan.directory for scan in tree.scans] == [tmp_path]
    assert tree.libraries == ()


@needs_permissions
def test_unreadable_subdirectory_is_an_error_and_siblings_are_scanned(tmp_path):
    for sub in ("a", "locked", "z"):
        (tmp_path / sub).mkdir()
        touch(tmp_path / sub, f"{sub}.jpg")
    locked = tmp_path / "locked"
    locked.chmod(0o000)
    try:
        tree = scan_tree(tmp_path, recursive=True)
    finally:
        locked.chmod(0o755)

    assert [scan.directory for scan in tree.scans] == [tmp_path, tmp_path / "a", tmp_path / "z"]
    assert len(tree.errors) == 1
    assert tree.errors[0].path == locked
    assert isinstance(tree.errors[0], ScanError)


def test_unreadable_root_is_an_error(tmp_path):
    tree = scan_tree(tmp_path / "missing", recursive=True)

    assert tree.scans == ()
    assert [error.path for error in tree.errors] == [tmp_path / "missing"]


def test_library_containing(tmp_path):
    library = tmp_path / "Photos Library.photoslibrary"
    (library / "originals").mkdir(parents=True)
    (tmp_path / "plain").mkdir()

    assert library_containing(library) == library.resolve()
    assert library_containing(library / "originals") == library.resolve()
    assert library_containing(tmp_path / "plain") is None


def test_sidecar_matches_same_stem_case_insensitively(tmp_path):
    media = tmp_path / "IMG_1.HEIC"
    sidecar = tmp_path / "img_1.aae"

    assert match_sidecars([media], [sidecar]) == [SidecarWarning(sidecar, media)]


def test_sidecar_matches_full_name_xmp(tmp_path):
    media = tmp_path / "DSC01.ARW"
    sidecar = tmp_path / "dsc01.arw.XMP"

    assert match_sidecars([media], [sidecar]) == [SidecarWarning(sidecar, media)]


def test_sidecar_with_unrelated_stem_or_directory_does_not_match(tmp_path):
    media = tmp_path / "IMG_1.HEIC"
    other_dir = tmp_path / "sub"

    assert match_sidecars([media], [tmp_path / "IMG_10.AAE", other_dir / "IMG_1.AAE"]) == []


def test_sidecar_warnings_are_sorted_and_unique(tmp_path):
    heic, mov = tmp_path / "IMG_1.HEIC", tmp_path / "IMG_1.MOV"
    aae = tmp_path / "IMG_1.AAE"

    warnings = match_sidecars([mov, heic, heic], [aae])

    assert warnings == [SidecarWarning(aae, heic), SidecarWarning(aae, mov)]


def test_sidecar_matching_scales_to_large_folders(tmp_path):
    media = [tmp_path / f"IMG_{n:05d}.HEIC" for n in range(5000)]
    sidecars = [tmp_path / f"IMG_{n:05d}.AAE" for n in range(5000)]

    warnings = match_sidecars(media, sidecars)

    assert len(warnings) == 5000
    assert warnings[0] == SidecarWarning(sidecars[0], media[0])


def scanned(sources):
    return [(source.root, [scan.directory for scan in source.tree.scans]) for source in sources]


@pytest.fixture
def nested(tmp_path):
    for sub in ("trip/day1", "trip/.private/day2", "other"):
        (tmp_path / sub).mkdir(parents=True)
    return tmp_path


def test_sources_are_each_scanned(nested):
    trip, other = nested / "trip", nested / "other"

    sources = scan_sources([trip, other], recursive=False)

    assert scanned(sources) == [(other, [other]), (trip, [trip])]


def test_same_root_twice_is_scanned_once(nested):
    other = nested / "other"
    (nested / "alias").symlink_to(other)

    sources = scan_sources([other, other, (nested / "alias").resolve()], recursive=True)

    assert scanned(sources) == [(other, [other])]


@pytest.mark.parametrize("order", [1, -1])
def test_recursive_drops_nested_source_covered_by_its_ancestor(nested, order):
    trip, day1 = nested / "trip", nested / "trip" / "day1"

    sources = scan_sources([trip, day1][::order], recursive=True)

    assert scanned(sources) == [(trip, [trip, day1])]


def test_without_recursive_nested_source_is_scanned_on_its_own(nested):
    trip, day1 = nested / "trip", nested / "trip" / "day1"

    sources = scan_sources([day1, trip], recursive=False)

    assert scanned(sources) == [(trip, [trip]), (day1, [day1])]


def test_recursive_keeps_nested_source_its_ancestor_does_not_reach(nested):
    trip, day2 = nested / "trip", nested / "trip" / ".private" / "day2"

    sources = scan_sources([trip, day2], recursive=True)

    assert scanned(sources) == [(trip, [trip, trip / "day1"]), (day2, [day2])]


def test_case_variant_of_a_root_is_scanned_once(nested):
    other = nested / "other"
    variant = nested / "OTHER"
    if not variant.exists():
        pytest.skip("case-sensitive filesystem")

    sources = scan_sources([other, variant], recursive=False)

    assert len(sources) == 1


def test_missing_root_is_reported_by_its_scan(nested):
    missing = nested / "missing"

    sources = scan_sources([missing], recursive=True)

    assert [error.path for error in sources[0].tree.errors] == [missing]


def test_recursive_drops_descendant_when_ancestor_alias_is_spelled_deeper(nested, firmlink_of):
    trip, day1 = firmlink_of(nested) / "trip", nested / "trip" / "day1"

    sources = scan_sources([trip, day1], recursive=True)

    assert scanned(sources) == [(trip, [trip, trip / "day1"])]


@needs_permissions
def test_unreadable_root_given_twice_is_attempted_once(nested):
    other = nested / "other"
    other.chmod(0o000)
    try:
        sources = scan_sources([other, other], recursive=True)
    finally:
        other.chmod(0o755)

    assert [error.path for source in sources for error in source.tree.errors] == [other]


@needs_permissions
def test_unreadable_child_given_with_its_recursive_ancestor_is_attempted_once(nested):
    trip, day1 = nested / "trip", nested / "trip" / "day1"
    day1.chmod(0o000)
    try:
        sources = scan_sources([day1, trip], recursive=True)
    finally:
        day1.chmod(0o755)

    assert [source.root for source in sources] == [trip]
    assert [error.path for error in sources[0].tree.errors] == [day1]


def identity(path):
    info = os.stat(path)
    return info.st_dev, info.st_ino


@pytest.fixture
def with_dest(nested):
    dest = nested / "trip" / "all"
    (dest / "sub").mkdir(parents=True)
    touch(dest, "2024-05-03_143025_00.jpg")
    touch(dest / "sub", "IMG_9.JPG")
    return dest


def test_destination_inside_recursive_source_is_not_scanned(nested, with_dest):
    trip = nested / "trip"

    sources = scan_sources([trip], recursive=True, exclude=identity(with_dest))

    assert scanned(sources) == [(trip, [trip, trip / "day1"])]
    assert all(path.parent not in (with_dest, with_dest / "sub") for scan in sources[0].tree.scans for path in scan.media)


def test_destination_given_as_its_own_recursive_source_is_scanned(nested, with_dest):
    trip = nested / "trip"

    sources = scan_sources([trip, with_dest], recursive=True, exclude=identity(with_dest))

    assert scanned(sources) == [
        (trip, [trip, trip / "day1"]),
        (with_dest, [with_dest, with_dest / "sub"]),
    ]


def test_no_exclusion_keeps_current_results(nested, with_dest):
    trip = nested / "trip"

    sources = scan_sources([trip], recursive=True, exclude=None)

    assert scanned(sources) == [(trip, [trip, with_dest, with_dest / "sub", trip / "day1"])]
