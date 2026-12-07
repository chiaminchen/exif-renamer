from datetime import datetime, timedelta

import pytest

from exif_renamer.duplicates import Candidate, find_duplicates, sha256

T = datetime(2026, 5, 3, 14, 30, 25)


class SpyHasher:
    def __init__(self):
        self.calls = []

    def __call__(self, path):
        self.calls.append(path)
        return sha256(path)


def put(directory, name, data=b"same"):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_bytes(data)
    return path


def candidate(path, *, time=T, source="metadata", relative=None):
    return Candidate(path, source, time, relative if relative is not None else path.name)


@pytest.fixture
def dirs(tmp_path):
    return tmp_path / "dest", tmp_path / "a", tmp_path / "b"


def test_different_sizes_are_never_hashed(dirs):
    dest, a, b = dirs
    d = put(dest, "x.jpg", b"one")
    s1 = put(a, "IMG_1.JPG", b"three")
    s2 = put(b, "IMG_2.JPG", b"seven!!")
    spy = SpyHasher()

    result = find_duplicates([d], [candidate(s1), candidate(s2)], hasher=spy)

    assert result.duplicates == {} and result.errors == {}
    assert spy.calls == []


def test_same_size_different_content_is_not_a_duplicate(dirs):
    dest, a, _ = dirs
    d = put(dest, "x.jpg", b"aaaa")
    s = put(a, "IMG_1.JPG", b"bbbb")

    assert find_duplicates([d], [candidate(s)]).duplicates == {}


def test_destination_file_wins_over_any_source(dirs):
    dest, a, _ = dirs
    d = put(dest, "zzz.jpg")
    s = put(a, "IMG_1.JPG")

    result = find_duplicates([d], [candidate(s, time=T - timedelta(days=1), relative="a")])

    assert result.duplicates == {s: d}


def test_first_destination_name_is_the_keeper_and_destination_files_are_never_duplicates(dirs):
    dest, a, _ = dirs
    d2 = put(dest, "b.jpg")
    d1 = put(dest, "A.jpg")
    s = put(a, "IMG_1.JPG")

    result = find_duplicates([d2, d1], [candidate(s)])

    assert result.duplicates == {s: d1}


def test_metadata_wins_over_mtime_and_missing_time_source(dirs):
    _, a, b = dirs
    meta = put(a, "IMG_1.JPG")
    mtime = put(b, "IMG_1.JPG")
    joined = put(b, "IMG_2.MOV")

    result = find_duplicates(
        [],
        [
            candidate(mtime, source="mtime", time=T - timedelta(days=1), relative="b"),
            candidate(joined, source=None, time=T - timedelta(days=2), relative="c"),
            candidate(meta, relative="z"),
        ],
    )

    assert result.duplicates == {mtime: meta, joined: meta}


def test_earlier_timestamp_wins(dirs):
    _, a, b = dirs
    late = put(a, "IMG_1.JPG")
    early = put(b, "IMG_1.JPG")

    result = find_duplicates([], [candidate(late, relative="a"), candidate(early, time=T - timedelta(seconds=1))])

    assert result.duplicates == {late: early}


def test_relative_path_then_absolute_path_break_ties(dirs, tmp_path):
    _, a, b = dirs
    rel_b = put(a, "IMG_1.JPG")
    rel_a = put(b, "IMG_1.JPG")
    assert find_duplicates([], [candidate(rel_b, relative="b"), candidate(rel_a, relative="a")]).duplicates == {
        rel_b: rel_a
    }

    first = put(tmp_path / "p", "IMG_1.JPG")
    second = put(tmp_path / "q", "IMG_1.JPG")
    result = find_duplicates([], [candidate(second, relative="x"), candidate(first, relative="x")])
    assert result.duplicates == {second: first}


def test_three_identical_sources_keep_one(dirs, tmp_path):
    _, a, b = dirs
    c = tmp_path / "c"
    p1, p2, p3 = put(a, "1.jpg"), put(b, "2.jpg"), put(c, "3.jpg")

    result = find_duplicates(
        [], [candidate(p3, time=T + timedelta(seconds=2)), candidate(p1), candidate(p2, time=T + timedelta(seconds=1))]
    )

    assert result.duplicates == {p2: p1, p3: p1}


def test_destination_only_buckets_are_not_hashed(dirs):
    dest, a, _ = dirs
    d1, d2 = put(dest, "1.jpg"), put(dest, "2.jpg")
    s = put(a, "IMG_1.JPG", b"different size")
    spy = SpyHasher()

    result = find_duplicates([d1, d2], [candidate(s)], hasher=spy)

    assert result.duplicates == {}
    assert spy.calls == []


def test_each_file_is_hashed_once(dirs):
    dest, a, b = dirs
    d = put(dest, "1.jpg")
    s1, s2 = put(a, "IMG_1.JPG"), put(b, "IMG_1.JPG")
    spy = SpyHasher()

    find_duplicates([d, d], [candidate(s1), candidate(s2, relative="z"), candidate(d)], hasher=spy)

    assert sorted(spy.calls) == sorted([d, s1, s2])


def test_candidate_that_is_a_destination_file_ranks_as_destination(dirs):
    dest, a, _ = dirs
    d = put(dest, "IMG_9.JPG")
    s = put(a, "IMG_1.JPG")

    result = find_duplicates([d], [candidate(s, time=T - timedelta(days=1)), candidate(d)])

    assert result.duplicates == {s: d}


def test_unreadable_files_are_reported_and_dropped(dirs):
    dest, a, b = dirs
    d = put(dest, "1.jpg")
    s1, s2 = put(a, "IMG_1.JPG"), put(b, "IMG_2.JPG")
    gone = a / "gone.jpg"

    def hasher(path):
        if path in (d, s1):
            raise PermissionError(13, "Permission denied")
        return sha256(path)

    result = find_duplicates([d], [candidate(s1), candidate(s2), candidate(gone)], hasher=hasher)

    assert result.duplicates == {}
    assert result.errors == {d: "Permission denied", s1: "Permission denied", gone: "No such file or directory"}
