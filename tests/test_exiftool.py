import json
import shutil
import subprocess
from pathlib import Path

import pytest

from exif_renamer.exiftool import (
    INSTALL_HINT,
    ExiftoolError,
    ExiftoolNotFoundError,
    build_argfile,
    ensure_exiftool,
    read_metadata,
)

# Smallest valid baseline JPEG (1x1, arithmetic coded); exiftool can add EXIF to it.
MINIMAL_JPEG = bytes.fromhex(
    "FFD8FFDB004300030202020203020202030303030406040404040408060605060908"
    "0A0A090809090A0C0F0C0A0B0E0B09090D110D0E0F101011100A0C12131210130F101010"
    "FFC9000B080001000101011100FFCC000600101005FFDA0008010100003F00D2CF20FFD9"
)


class FakeRunner:
    def __init__(self, respond):
        self.respond = respond
        self.calls: list[str] = []

    def __call__(self, executable: str, argfile: str) -> subprocess.CompletedProcess[str]:
        self.calls.append(argfile)
        return self.respond(sent_paths(argfile))


def sent_paths(argfile: str) -> list[str]:
    return [
        line.removeprefix("#[CSTR]").replace("\\n", "\n").replace("\\\\", "\\")
        for line in argfile.splitlines()
        if line.startswith("#[CSTR]")
    ]


def completed(stdout: str, returncode: int = 0, stderr: str = ""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


def echo_all(paths: list[str]):
    entries = [{"SourceFile": p, "EXIF:ExifIFD:DateTimeOriginal": "2026:05:03 14:30:25"} for p in paths]
    return completed(json.dumps(entries))


def test_ensure_exiftool_returns_path():
    assert ensure_exiftool(lambda name: "/opt/homebrew/bin/exiftool") == "/opt/homebrew/bin/exiftool"


def test_ensure_exiftool_raises_with_install_hint():
    with pytest.raises(ExiftoolNotFoundError, match="brew install exiftool"):
        ensure_exiftool(lambda name: None)
    assert "brew install exiftool" in INSTALL_HINT


def test_argfile_lists_options_tags_and_escaped_paths():
    argfile = build_argfile(["/a/IMG_0001.HEIC", "/a/new\nline.jpg", "/a/back\\slash.jpg"])
    lines = argfile.splitlines()

    assert lines[:5] == ["-json", "-G0:1", "-a", "-charset", "filename=utf8"]
    assert "-Keys:CreationDate" in lines
    assert "-Apple:ContentIdentifier" in lines
    assert "-api" not in lines
    assert lines[-3:] == [
        "#[CSTR]/a/IMG_0001.HEIC",
        "#[CSTR]/a/new\\nline.jpg",
        "#[CSTR]/a/back\\\\slash.jpg",
    ]


def test_read_metadata_returns_records_in_input_order(tmp_path):
    paths = [tmp_path / "b.jpg", tmp_path / "a.jpg"]
    runner = FakeRunner(echo_all)

    records = read_metadata(paths, runner=runner)

    assert list(records) == paths
    assert records[paths[0]]["SourceFile"] == str(paths[0])


def test_read_metadata_sends_absolute_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    runner = FakeRunner(echo_all)

    records = read_metadata([Path("-x.jpg")], runner=runner)

    assert sent_paths(runner.calls[0]) == [str(tmp_path / "-x.jpg")]
    assert "Error" not in records[Path("-x.jpg")]


def test_read_metadata_chunks_paths(tmp_path):
    paths = [tmp_path / f"{i}.jpg" for i in range(5)]
    runner = FakeRunner(echo_all)

    records = read_metadata(paths, runner=runner, chunk_size=2)

    assert [len(sent_paths(call)) for call in runner.calls] == [2, 2, 1]
    assert len(records) == 5


def test_partial_failure_keeps_good_records_and_flags_missing(tmp_path):
    good, bad = tmp_path / "good.jpg", tmp_path / "bad.jpg"

    def respond(paths):
        return completed(
            json.dumps([{"SourceFile": str(good)}]),
            returncode=1,
            stderr=f"Error: File not found - {bad}\n    1 files could not be read\n",
        )

    records = read_metadata([good, bad], runner=FakeRunner(respond))

    assert "Error" not in records[good]
    assert records[bad]["Error"] == f"Error: File not found - {bad}"


def test_all_files_unreadable_yields_error_records(tmp_path):
    path = tmp_path / "gone.jpg"
    records = read_metadata([path], runner=FakeRunner(lambda paths: completed("", returncode=1)))

    assert records[path]["Error"] == "exiftool returned no metadata"


def test_unexpected_exit_code_raises(tmp_path):
    runner = FakeRunner(lambda paths: completed("", returncode=2, stderr="boom"))

    with pytest.raises(ExiftoolError, match="status 2"):
        read_metadata([tmp_path / "a.jpg"], runner=runner)


def test_invalid_json_raises(tmp_path):
    runner = FakeRunner(lambda paths: completed("not json"))

    with pytest.raises(ExiftoolError, match="invalid JSON"):
        read_metadata([tmp_path / "a.jpg"], runner=runner)


@pytest.mark.skipif(shutil.which("exiftool") is None, reason="exiftool not installed")
def test_real_exiftool_reads_written_tags(tmp_path):
    photo = tmp_path / "new\nline photo.jpg"
    photo.write_bytes(MINIMAL_JPEG)
    subprocess.run(
        [
            "exiftool", "-q", "-overwrite_original",
            "-DateTimeOriginal=2026:05:03 14:30:25",
            "-SubSecTimeOriginal=012",
            str(photo),
        ],
        check=True,
    )

    records = read_metadata([photo, tmp_path / "missing.jpg"], executable=ensure_exiftool())

    assert records[photo]["EXIF:ExifIFD:DateTimeOriginal"] == "2026:05:03 14:30:25"
    assert records[photo]["EXIF:ExifIFD:SubSecTimeOriginal"] == "012"
    assert "File not found" in records[tmp_path / "missing.jpg"]["Error"]


@pytest.mark.skipif(shutil.which("exiftool") is None, reason="exiftool not installed")
@pytest.mark.parametrize("fallback_mtime", [False, True])
def test_real_exiftool_format_error_is_an_error_not_missing_metadata(tmp_path, fallback_mtime):
    from exif_renamer.capture import resolve_captures

    broken = tmp_path / "broken.heic"
    broken.write_bytes(bytes(range(40)))

    [info] = resolve_captures([broken], fallback_mtime=fallback_mtime)

    assert info.status == "error"
    assert info.error == "File format error"
    assert info.capture_time is None
