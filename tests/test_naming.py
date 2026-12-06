from datetime import datetime

import pytest

from exif_renamer.naming import parse_formatted_stem, target_extension, target_name

T = datetime(2026, 5, 3, 14, 30, 25)


@pytest.mark.parametrize(
    ("suffix", "expected"),
    [(".JPEG", ".jpg"), (".jpeg", ".jpg"), (".JPG", ".jpg"), (".HEIC", ".heic"), (".tif", ".tif"),
     (".TIFF", ".tiff"), (".heif", ".heif"), (".MOV", ".mov"), (".ARW", ".arw")],
)
def test_target_extension(suffix, expected):
    assert target_extension(suffix) == expected


@pytest.mark.parametrize(
    ("seq", "expected"),
    [(0, "2026-05-03_143025_00.jpg"), (9, "2026-05-03_143025_09.jpg"),
     (10, "2026-05-03_143025_10.jpg"), (100, "2026-05-03_143025_100.jpg")],
)
def test_target_name(seq, expected):
    assert target_name(T, seq, ".JPEG") == expected


@pytest.mark.parametrize(
    ("stem", "expected"),
    [("2026-05-03_143025_00", (T, 0)), ("2026-05-03_143025_10", (T, 10)), ("2026-05-03_143025_100", (T, 100))],
)
def test_parse_formatted_stem(stem, expected):
    assert parse_formatted_stem(stem) == expected


@pytest.mark.parametrize(
    "stem",
    ["2026-02-30_143025_00", "2026-05-03_253025_00", "0000-00-00_000000_00", "2026-05-03_143025_0",
     "2026-05-03_143025_007", "2026-05-03_143025_00 copy", "IMG_2026-05-03_143025_00", "2026-05-03-143025_00",
     "IMG_0001"],
)
def test_parse_rejects_non_canonical_stems(stem):
    assert parse_formatted_stem(stem) is None
