import os
from pathlib import Path

import pytest


def _identity(path):
    info = os.stat(path)
    return info.st_dev, info.st_ino


@pytest.fixture
def firmlink_of():
    """Return the macOS firmlink spelling of a directory, or skip the test."""

    def alias_of(path):
        alias = Path("/System/Volumes/Data") / path.relative_to(path.anchor)
        if not alias.is_dir() or _identity(alias) != _identity(path) or alias.resolve() != alias:
            pytest.skip("no firmlink alias for tmp_path")
        return alias

    return alias_of
