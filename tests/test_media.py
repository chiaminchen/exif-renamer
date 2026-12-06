from pathlib import Path

import pytest

from exif_renamer.media import media_kind


@pytest.mark.parametrize("name", ["a.jpg", "a.JPEG", "a.HEIC", "a.heif", "a.ARW", "a.cr3", "a.Tiff", "a.srw"])
def test_photo_extensions(name):
    assert media_kind(Path(name)) == "photo"


@pytest.mark.parametrize("name", ["a.MOV", "a.mp4", "a.M4V", "a.3gp", "a.mts", "a.M2TS", "a.avi", "a.mkv"])
def test_video_extensions(name):
    assert media_kind(Path(name)) == "video"


@pytest.mark.parametrize("name", ["a.AAE", "a.xmp", "a.txt", "README", ".DS_Store", "a.jpg.bak"])
def test_unsupported_extensions(name):
    assert media_kind(Path(name)) is None
