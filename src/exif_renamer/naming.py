"""Target filename format: YYYY-MM-DD_HHMMSS_NN.<ext>."""

import re
from datetime import datetime

_FORMATTED_STEM = re.compile(r"^(\d{4})-(\d{2})-(\d{2})_(\d{2})(\d{2})(\d{2})_(\d{2,})$")


def target_extension(suffix: str) -> str:
    """Lowercase the extension and canonicalize .jpeg to .jpg."""
    lowered = suffix.lower()
    return ".jpg" if lowered == ".jpeg" else lowered


def target_stem(capture_time: datetime, seq: int) -> str:
    return f"{capture_time:%Y-%m-%d_%H%M%S}_{seq:02d}"


def target_name(capture_time: datetime, seq: int, suffix: str) -> str:
    return target_stem(capture_time, seq) + target_extension(suffix)


def parse_formatted_stem(stem: str) -> tuple[datetime, int] | None:
    """Return (capture time, seq) for a canonical formatted stem, else None."""
    match = _FORMATTED_STEM.match(stem)
    if match is None:
        return None
    *parts, seq_text = match.groups()
    try:
        capture_time = datetime(*(int(part) for part in parts))
    except ValueError:
        return None
    seq = int(seq_text)
    # "_007" is not what target_stem would produce, so it claims nothing.
    if target_stem(capture_time, seq) != stem:
        return None
    return capture_time, seq
