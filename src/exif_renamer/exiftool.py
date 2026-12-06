"""Batch metadata reading through the local exiftool binary."""

import json
import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

INSTALL_HINT = "Install it with: brew install exiftool"

# Plan-level tag names, requested as -<Group>:<Tag>. Output keys use -G0:1, so
# each key reads "<family0>[:<family1>]:<Tag>", for example
# "QuickTime:Keys:CreationDate", "EXIF:ExifIFD:DateTimeOriginal", or
# "QuickTime:CreateDate" when both families share a name.
TAGS = (
    "EXIF:DateTimeOriginal",
    "EXIF:CreateDate",
    "EXIF:SubSecTimeOriginal",
    "XMP:DateTimeOriginal",
    "Keys:CreationDate",
    "QuickTime:CreationDate",
    "QuickTime:DateTimeOriginal",
    "QuickTime:CreateDate",
    "QuickTime:MediaCreateDate",
    "QuickTime:TrackCreateDate",
    "Apple:ContentIdentifier",
    "QuickTime:ContentIdentifier",
    "Keys:ContentIdentifier",
    # Read errors only reach the JSON when requested alongside specific tags.
    "ExifTool:Error",
)

CHUNK_SIZE = 500

# Exit code 1 means some files could not be read; the JSON for the rest is valid.
_PARTIAL_FAILURE_EXIT_CODES = (0, 1)

Record = dict[str, object]
Runner = Callable[[str, str], subprocess.CompletedProcess[str]]


class ExiftoolNotFoundError(RuntimeError):
    def __init__(self) -> None:
        super().__init__(f"exiftool was not found on PATH. {INSTALL_HINT}")


class ExiftoolError(RuntimeError):
    pass


def ensure_exiftool(which: Callable[[str], str | None] = shutil.which) -> str:
    executable = which("exiftool")
    if executable is None:
        raise ExiftoolNotFoundError()
    return executable


def _run(executable: str, argfile: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [executable, "-@", "-"],
        input=argfile,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _cstr_line(value: str) -> str:
    # exiftool reads "#[CSTR]" argfile lines as C strings, which keeps paths
    # with newlines or backslashes intact on a one-argument-per-line format.
    escaped = (
        value.replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f"#[CSTR]{escaped}"


def build_argfile(paths: Sequence[str]) -> str:
    lines = ["-json", "-G0:1", "-a", "-charset", "filename=utf8"]
    lines += [f"-{tag}" for tag in TAGS]
    lines += [_cstr_line(path) for path in paths]
    return "\n".join(lines) + "\n"


def _stderr_line_for(stderr: str, path: str) -> str | None:
    for line in stderr.splitlines():
        if line.startswith("Error") and line.rstrip().endswith(path):
            return line.strip()
    return None


def _read_chunk(executable: str, sent: list[str], runner: Runner) -> dict[str, Record]:
    result = runner(executable, build_argfile(sent))
    if result.returncode not in _PARTIAL_FAILURE_EXIT_CODES:
        raise ExiftoolError(
            f"exiftool exited with status {result.returncode}: {result.stderr.strip()}"
        )
    output = result.stdout.strip()
    try:
        entries = json.loads(output) if output else []
    except json.JSONDecodeError as exc:
        raise ExiftoolError(f"exiftool returned invalid JSON: {exc}") from exc
    if not isinstance(entries, list):
        raise ExiftoolError("exiftool returned JSON that is not a list")

    records = {
        entry["SourceFile"]: entry
        for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("SourceFile"), str)
    }
    for path in sent:
        if path not in records:
            message = _stderr_line_for(result.stderr, path) or "exiftool returned no metadata"
            records[path] = {"SourceFile": path, "Error": message}
    return records


def read_metadata(
    paths: Sequence[Path],
    *,
    executable: str = "exiftool",
    runner: Runner = _run,
    chunk_size: int = CHUNK_SIZE,
) -> dict[Path, Record]:
    """Return one raw exiftool record per input path, in input order.

    Files exiftool cannot read get a record with an "Error" key.
    """
    # Absolute paths keep a relative name such as "-x.jpg" from being read as
    # an option.
    sent_for = {path: str(path.absolute()) for path in paths}
    unique_sent = list(dict.fromkeys(sent_for.values()))

    by_sent: dict[str, Record] = {}
    for start in range(0, len(unique_sent), chunk_size):
        chunk = unique_sent[start : start + chunk_size]
        by_sent.update(_read_chunk(executable, chunk, runner))

    return {path: by_sent[sent_for[path]] for path in paths}
