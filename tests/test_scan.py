from exif_renamer.scan import SidecarWarning, match_sidecars, scan_directory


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
