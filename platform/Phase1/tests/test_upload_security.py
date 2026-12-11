import io
import tempfile
import zipfile
from pathlib import Path

import pytest

from config import Limits, MB
from services.source_upload import UploadedItem, sanitize_member_path, stage_uploads
from tests.helpers import SMALL_LIMITS, make_zip

C_SRC = b"int f(int a){ if (a) { return 1; } return 0; }\n"


def stage(items, limits=SMALL_LIMITS):
    return stage_uploads(items, limits)


# ---- path sanitising --------------------------------------------------------
@pytest.mark.parametrize("name", ["../evil.c", "a/../../evil.c", "/etc/evil.c", "C:/evil.c", "..\\evil.c",
                                  "a\\..\\..\\evil.c", "a\x00b.c", "", "./", ".."])
def test_unsafe_names_rejected(name):
    assert sanitize_member_path(name) is None


def test_safe_names_normalised():
    assert str(sanitize_member_path("src\\drivers/./uart.c")) == "src/drivers/uart.c"


# ---- ZIP handling -----------------------------------------------------------
def test_zip_path_traversal_is_not_extracted(tmp_path):
    outside_before = set(Path(tempfile.gettempdir()).glob("evil*.c"))
    data = make_zip({"../evil.c": C_SRC, "/abs_evil.c": C_SRC, "ok/good.c": C_SRC})
    project = stage([UploadedItem("p.zip", data)])
    try:
        assert [f.display_path for f in project.files] == ["ok/good.c"]
        assert sum(1 for s in project.skipped if s.category == "unsafe") == 2
        assert set(Path(tempfile.gettempdir()).glob("evil*.c")) == outside_before
        assert not (project.workspace.parent / "evil.c").exists()
        for f in project.files:                       # everything lives inside the workspace
            assert project.workspace.resolve() in f.disk_path.resolve().parents
    finally:
        project.cleanup()


def test_directory_structure_and_duplicate_names_preserved():
    data = make_zip({"a/main.c": C_SRC, "b/main.c": C_SRC, "docs/readme.txt": b"hi", "build/app.exe": b"MZ"})
    project = stage([UploadedItem("proj.zip", data)])
    try:
        assert sorted(f.display_path for f in project.files) == ["a/main.c", "b/main.c"]
        assert len({f.disk_path for f in project.files}) == 2
        reasons = {s.path: s.category for s in project.skipped}
        assert reasons["docs/readme.txt"] == "unsupported" and reasons["build/app.exe"] == "unsupported"
        assert project.files_received == 4
    finally:
        project.cleanup()


def test_duplicate_filenames_from_separate_uploads_get_unique_display_names():
    project = stage([UploadedItem("main.c", C_SRC), UploadedItem("main.c", C_SRC)])
    try:
        assert sorted(f.display_path for f in project.files) == ["main (2).c", "main.c"]
    finally:
        project.cleanup()


def test_symlink_and_nested_zip_and_ignored_dir_skipped():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        link = zipfile.ZipInfo("link.c")
        link.external_attr = (0o120777 << 16)
        zf.writestr(link, "/etc/passwd")
        zf.writestr("inner.zip", b"PK\x03\x04")
        zf.writestr(".git/hooks/x.c", C_SRC)
        zf.writestr("src/real.c", C_SRC)
    project = stage([UploadedItem("p.zip", buf.getvalue())])
    try:
        assert [f.display_path for f in project.files] == ["src/real.c"]
        cats = {s.path: s.category for s in project.skipped}
        assert cats["link.c"] == "unsafe" and cats["inner.zip"] == "unsupported" and cats[".git/hooks/x.c"] == "ignored"
    finally:
        project.cleanup()


def test_zip_bomb_ratio_and_size_limits():
    limits = Limits(50 * MB, 50 * MB, 1000, 1 * MB, 200, 5 * MB)
    bomb = make_zip({"big.c": b"/" + b"a" * (900 * 1024)})            # highly compressible
    project = stage([UploadedItem("bomb.zip", bomb)], limits)
    try:
        assert not project.files and project.skipped[0].category == "unsafe"
    finally:
        project.cleanup()
    too_big = make_zip({"huge.c": (b"int x;\n" * 300000)})              # ~2 MB > 1 MB source limit
    project = stage([UploadedItem("big.zip", too_big)], limits)
    try:
        assert not project.files and project.skipped[0].category == "too_large"
    finally:
        project.cleanup()


def test_too_many_members_rejected():
    limits = Limits(50 * MB, 50 * MB, 3, 1 * MB, 200, 5 * MB)
    project = stage([UploadedItem("m.zip", make_zip({f"f{i}.c": C_SRC for i in range(5)}))], limits)
    try:
        assert not project.files and any("too many" in e for e in project.errors)
    finally:
        project.cleanup()


def test_extracted_total_limit():
    limits = Limits(50 * MB, len(C_SRC) * 2, 1000, 1 * MB, 200, 5 * MB)
    project = stage([UploadedItem("t.zip", make_zip({f"f{i}.c": C_SRC for i in range(6)}))], limits)
    try:
        assert len(project.files) == 2 and any("extracted size limit" in e for e in project.errors)
    finally:
        project.cleanup()


# ---- error handling ---------------------------------------------------------
def test_invalid_zip_reports_error():
    project = stage([UploadedItem("broken.zip", b"this is not a zip file at all")])
    try:
        assert project.errors and "not a valid ZIP" in project.errors[0] and not project.files
    finally:
        project.cleanup()


def test_truncated_zip_reports_error():
    data = make_zip({"a.c": C_SRC})
    project = stage([UploadedItem("cut.zip", data[: len(data) // 2])])
    try:
        assert project.errors and not project.files
    finally:
        project.cleanup()


def test_empty_upload_and_empty_project_and_no_sources():
    p1 = stage([UploadedItem("a.c", b"")])
    p2 = stage([UploadedItem("p.zip", make_zip({}))])
    p3 = stage([UploadedItem("p.zip", make_zip({"readme.md": b"x", "data.bin": b"\x00"}))])
    try:
        assert p1.errors and not p1.files
        assert not p2.files
        assert not p3.files and len(p3.skipped) == 2
    finally:
        for p in (p1, p2, p3):
            p.cleanup()


def test_unsupported_and_binary_single_files():
    project = stage([UploadedItem("notes.txt", b"hello"), UploadedItem("fake.c", b"\x00\x01\x02\x03"),
                     UploadedItem("report.xlsx", b"PK")])
    try:
        assert not project.files
        by_path = {s.path: s for s in project.skipped}
        assert by_path["notes.txt"].category == "unsupported"
        assert by_path["fake.c"].category == "invalid"
        assert "Excel" in by_path["report.xlsx"].reason
    finally:
        project.cleanup()


def test_upload_over_limit_rejected():
    limits = Limits(10, 50 * MB, 1000, 1 * MB, 200, 5 * MB)
    project = stage([UploadedItem("big.c", C_SRC)], limits)
    try:
        assert project.errors and not project.files
    finally:
        project.cleanup()


def test_uploaded_code_is_never_executed(tmp_path):
    marker = tmp_path / "executed.txt"
    evil_py = f"open({str(marker)!r}, 'w').write('x')\n".encode()
    project = stage([UploadedItem("evil.py", evil_py)])
    try:
        assert project.files == [] and [x.category for x in project.skipped] == ["unsupported"]
        assert not marker.exists()
    finally:
        project.cleanup()


def test_cleanup_removes_workspace():
    project = stage([UploadedItem("a.c", C_SRC)])
    ws = project.workspace
    assert ws.exists()
    project.cleanup()
    assert not ws.exists()


# ---- compile_commands.json is subject to the SAME limits as every other ZIP member (v5.2.1) ----------------------------
# v5.2 handled a compile_commands.json member in its own branch BEFORE the ratio and cumulative checks: it was written
# with only the (large) upload cap, every copy was written, and none counted towards the extracted-size total.
# Small limits and generated fixtures are used on purpose; nothing here is large.
import json
import os

from services import source_upload
from services.source_upload import _ExtractionStop, _stream_to_file

DB = "compile_commands.json"


def db_text(min_bytes: int, first_file: str = "/p/a.c") -> bytes:
    """A valid, moderately compressible compile database of at least ``min_bytes`` (ratio far below 200)."""
    entries = [{"directory": "/p", "file": first_file, "command": f"cc -DX{i * 7919 % 1000} -I/p/inc{i % 13} -c {first_file}"}
               for i in range(1)]
    i = 1
    while len(json.dumps(entries)) < min_bytes:
        entries.append({"directory": "/p", "file": f"/p/f{i}.c", "command": f"cc -DX{i * 7919 % 1000} -I/p/inc{i % 13} -c f{i}.c"})
        i += 1
    return json.dumps(entries).encode()


def lim(upload=50 * MB, extracted=50 * MB, members=1000, source=1 * MB, ratio=200):
    return Limits(upload, extracted, members, source, ratio, 5 * MB)


def db_files_on_disk(project):
    return sorted(project.workspace.rglob(DB))


def total_bytes_on_disk(project):
    return sum(p.stat().st_size for p in project.workspace.rglob("*") if p.is_file())


def test_ordinary_oversized_source_file_is_not_written():
    big = b"int x;\n" * 1000                                           # ~7 KB
    project = stage([UploadedItem("p.zip", make_zip({"big.c": big, "ok.c": C_SRC}))], lim(source=2000))
    try:
        assert [f.display_path for f in project.files] == ["ok.c"]
        assert {s.path: s.category for s in project.skipped}["big.c"] == "too_large"
        assert not list(project.workspace.rglob("big.c"))
    finally:
        project.cleanup()


def test_oversized_compile_db_in_zip_is_not_written():
    db = db_text(20_000)
    data = make_zip({DB: db, "a.c": C_SRC})
    assert len(data) < 4096 < len(db)                                  # fixture sanity: the ZIP passes, the entry does not
    project = stage([UploadedItem("p.zip", data)], lim(upload=4096))
    try:
        assert not project.compile_dbs and not db_files_on_disk(project)
        assert {s.path: s.category for s in project.skipped}[DB] == "too_large"
        assert [f.display_path for f in project.files] == ["a.c"]      # the rest of the project is unaffected
    finally:
        project.cleanup()


def test_highly_compressed_compile_db_is_rejected_by_the_ratio_limit():
    bomb = b"[" + b" " * 600_000 + b"]"                                # compresses ~1000:1
    project = stage([UploadedItem("p.zip", make_zip({DB: bomb, "a.c": C_SRC}))], lim())
    try:
        assert not project.compile_dbs and not db_files_on_disk(project)
        assert {s.path: s.category for s in project.skipped}[DB] == "unsafe"
        assert total_bytes_on_disk(project) == len(C_SRC)              # only the ordinary source was written
    finally:
        project.cleanup()


def test_compile_db_larger_than_the_cumulative_limit_is_not_written_scaled_poc():
    """Scaled version of the audit's proof of concept: a database far above the cumulative limit must not reach the disk."""
    db = db_text(100_000)
    project = stage([UploadedItem("p.zip", make_zip({DB: db}))], lim(extracted=3000))
    try:
        assert not project.compile_dbs and not db_files_on_disk(project)
        assert any("extracted size limit" in e for e in project.errors)
        assert total_bytes_on_disk(project) <= 3000
    finally:
        project.cleanup()


def test_compile_db_counts_towards_the_cumulative_limit():
    db = db_text(2000)
    budget = len(db) + len(C_SRC) + 10                                 # fits the database plus ONE small source, not two
    entries = {DB: db, "a.c": C_SRC, "b.c": C_SRC, "c.c": C_SRC}
    project = stage([UploadedItem("p.zip", make_zip(entries))], lim(extracted=budget))
    try:
        assert len(project.compile_dbs) == 1
        assert len(project.files) == 1 and any("extracted size limit" in e for e in project.errors)
        assert total_bytes_on_disk(project) <= budget
    finally:
        project.cleanup()


def test_cumulative_overflow_across_several_zips_includes_compile_dbs():
    db = db_text(2000)
    budget = len(db) + 100
    items = [UploadedItem("one.zip", make_zip({DB: db})), UploadedItem("two.zip", make_zip({"sub/" + DB: db, "x.c": C_SRC * 5}))]
    project = stage(items, lim(extracted=budget))
    try:
        assert total_bytes_on_disk(project) <= budget
        assert len(db_files_on_disk(project)) == 1
    finally:
        project.cleanup()


def test_multiple_compile_dbs_in_a_zip_only_the_first_is_written():
    dbs = {f"m{i}/{DB}": db_text(1500, f"/p/m{i}.c") for i in range(5)}
    project = stage([UploadedItem("p.zip", make_zip({**dbs, "a.c": C_SRC}))], lim(extracted=len(dbs["m0/" + DB]) * 2))
    try:
        assert len(project.compile_dbs) == 1 and len(db_files_on_disk(project)) == 1
        assert project.compile_dbs[0].read_bytes() == dbs["m0/" + DB]      # the first one, as before
        assert sum("only the first" in e for e in project.errors) == 4
        assert total_bytes_on_disk(project) <= len(dbs["m0/" + DB]) * 2    # the four others never reached the disk
    finally:
        project.cleanup()


def test_multiple_separately_uploaded_compile_dbs_only_the_first_is_written():
    a, b = db_text(1000, "/p/a.c"), db_text(1000, "/p/b.c")
    project = stage([UploadedItem(DB, a), UploadedItem(DB, b)])
    try:
        assert len(project.compile_dbs) == 1 and project.compile_dbs[0].read_bytes() == a
        assert len(db_files_on_disk(project)) == 1 and any("only the first" in e for e in project.errors)
    finally:
        project.cleanup()


def test_valid_compile_db_in_a_zip_is_still_staged_with_its_sources():
    db = json.dumps([{"directory": "/p", "file": "/p/src/a.c", "command": "cc -DX=1 -c src/a.c"}]).encode()
    project = stage([UploadedItem("p.zip", make_zip({"src/a.c": C_SRC, "build/" + DB: db}))], lim(extracted=1 * MB))
    try:
        assert [f.display_path for f in project.files] == ["src/a.c"]
        assert len(project.compile_dbs) == 1 and project.compile_dbs[0].read_bytes() == db
        assert not project.errors and project.workspace.resolve() in project.compile_dbs[0].resolve().parents
    finally:
        project.cleanup()


def test_valid_single_compile_db_upload_is_still_staged():
    db = db_text(500)
    project = stage([UploadedItem(DB, db), UploadedItem("a.c", C_SRC)])
    try:
        assert len(project.compile_dbs) == 1 and project.compile_dbs[0].read_bytes() == db
        assert [f.display_path for f in project.files] == ["a.c"]
    finally:
        project.cleanup()


def test_compile_db_path_traversal_and_absolute_names_are_not_extracted():
    outside_before = set(Path(tempfile.gettempdir()).glob(DB))
    data = make_zip({"../" + DB: b"[]", "/abs/" + DB: b"[]", "a/../../" + DB: b"[]", "a.c": C_SRC})
    project = stage([UploadedItem("p.zip", data)])
    try:
        assert not project.compile_dbs and not db_files_on_disk(project)
        assert sum(1 for s in project.skipped if s.category == "unsafe") == 3
        assert set(Path(tempfile.gettempdir()).glob(DB)) == outside_before
    finally:
        project.cleanup()


def test_compile_db_symlink_entry_is_not_extracted():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        link = zipfile.ZipInfo(DB)
        link.external_attr = (0o120777 << 16)
        zf.writestr(link, "/etc/passwd")
        zf.writestr("a.c", C_SRC)
    project = stage([UploadedItem("p.zip", buf.getvalue())])
    try:
        assert not project.compile_dbs and not db_files_on_disk(project)
        assert {s.path: s.category for s in project.skipped}[DB] == "unsafe"
    finally:
        project.cleanup()


class _Endless:
    """A source of decompressed bytes that never ends: only the limits can stop it."""
    def __init__(self):
        self.reads = 0

    def read(self, n):
        self.reads += 1
        return b"x" * n


@pytest.mark.parametrize("kwargs,reason", [
    (dict(max_file_bytes=100_000, max_total_bytes=10**9), "file"),
    (dict(max_file_bytes=10**9, max_total_bytes=100_000), "total"),
    (dict(max_file_bytes=10**9, max_total_bytes=10**9, compress_size=100, max_ratio=200), "ratio"),
])
def test_streaming_counts_real_bytes_stops_at_once_and_removes_the_partial_file(tmp_path, kwargs, reason):
    """The limits act on bytes actually produced (not on header sizes), before they are written."""
    src, dest = _Endless(), tmp_path / "sub" / "out.bin"
    with pytest.raises(_ExtractionStop) as stop:
        _stream_to_file(src, dest, **kwargs)
    assert stop.value.reason == reason
    assert not dest.exists()
    assert src.reads < 10                                             # stopped immediately, not after draining the source


def test_streaming_never_writes_a_byte_beyond_the_limit(tmp_path, monkeypatch):
    written = []
    real_open = Path.open

    class Spy:
        def __init__(self, f):
            self.f = f

        def write(self, b):
            written.append(len(b))
            return self.f.write(b)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.f.close()
            return False

    monkeypatch.setattr(Path, "open", lambda self, *a, **k: Spy(real_open(self, *a, **k)) if self.name == "probe.bin" else real_open(self, *a, **k))
    with pytest.raises(_ExtractionStop):
        _stream_to_file(_Endless(), tmp_path / "probe.bin", 150_000, 10**9)
    assert 0 < sum(written) <= 150_000


def test_unexpected_failure_while_staging_removes_the_workspace(monkeypatch):
    before = set(Path(tempfile.gettempdir()).glob("utp_ws_*"))

    def boom(files):
        raise RuntimeError("simulated failure")
    monkeypatch.setattr(source_upload, "resolve_headers", boom)
    with pytest.raises(RuntimeError):
        stage([UploadedItem("p.zip", make_zip({"a.c": C_SRC, DB: db_text(500)}))])
    assert set(Path(tempfile.gettempdir()).glob("utp_ws_*")) == before


# ---- M-1: duplicate ZIP member paths -------------------------------------------------------
def _corrupt_nth_member_crc(zip_bytes: bytes, target_index: int) -> bytes:
    """Flip the CRC-32 in both the local header and central directory of the ``target_index``-th member."""
    buf = bytearray(zip_bytes)
    # 1. Local file header (PK\x03\x04, CRC32 at +14)
    pos = 0
    for idx in range(target_index + 1):
        sig = buf.find(b"PK\x03\x04", pos)
        assert sig != -1
        fname_len = int.from_bytes(buf[sig + 26:sig + 28], "little")
        extra_len = int.from_bytes(buf[sig + 28:sig + 30], "little")
        comp_size = int.from_bytes(buf[sig + 18:sig + 22], "little")
        data_start = sig + 30 + fname_len + extra_len
        if idx == target_index:
            buf[sig + 14] ^= 0xFF
            break
        pos = data_start + comp_size
    # 2. Central directory header (PK\x01\x02, CRC32 at +16) — this is what zipfile.ZipFile checks at EOF
    cd_pos = buf.find(b"PK\x01\x02")
    for idx in range(target_index + 1):
        assert cd_pos != -1
        fname_len = int.from_bytes(buf[cd_pos + 28:cd_pos + 30], "little")
        extra_len = int.from_bytes(buf[cd_pos + 30:cd_pos + 32], "little")
        cmt_len = int.from_bytes(buf[cd_pos + 32:cd_pos + 34], "little")
        if idx == target_index:
            buf[cd_pos + 16] ^= 0xFF
            return bytes(buf)
        cd_pos = buf.find(b"PK\x01\x02", cd_pos + 46 + fname_len + extra_len + cmt_len)
    raise AssertionError("member not found")


def test_m1_duplicate_identical_names_preserve_first_and_reject_second():
    first = b"int first_fn(void) { return 1; }\n"
    second = b"int second_fn(void) { return 2; }\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.c", first)
        zf.writestr("a.c", second)
    project = stage([UploadedItem("dup.zip", buf.getvalue())])
    try:
        assert [f.display_path for f in project.files] == ["a.c"]
        assert project.files[0].disk_path.read_bytes() == first
        assert any(s.category == "duplicate" for s in project.skipped)
    finally:
        project.cleanup()


def test_m1_valid_first_followed_by_corrupt_crc_duplicate_does_not_delete_first():
    first = b"int keep_me(void) { return 42; }\n"
    second = b"int corrupt_me(void) { return 99; }\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("a.c", first)
        zf.writestr("a.c", second)
    corrupted = _corrupt_nth_member_crc(buf.getvalue(), 1)
    project = stage([UploadedItem("dup_crc.zip", corrupted)])
    try:
        assert len(project.files) == 1
        assert project.files[0].disk_path.exists()
        assert project.files[0].disk_path.read_bytes() == first
        assert any(s.category == "duplicate" for s in project.skipped)
    finally:
        project.cleanup()


def test_m1_normalized_path_collisions_rejected():
    first = b"int one(void) { return 1; }\n"
    second = b"int two(void) { return 2; }\n"
    third = b"int three(void) { return 3; }\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("folder/a.c", first)
        zf.writestr("folder/./a.c", second)
        zf.writestr("folder\\a.c", third)
    project = stage([UploadedItem("norm.zip", buf.getvalue())])
    try:
        assert [f.display_path for f in project.files] == ["folder/a.c"]
        assert project.files[0].disk_path.read_bytes() == first
        assert sum(1 for s in project.skipped if s.category == "duplicate") == 2
        assert len({f.disk_path.resolve() for f in project.files}) == 1
    finally:
        project.cleanup()


def test_m1_case_only_and_unicode_collisions_rejected():
    first = b"int lower_fn(void) { return 1; }\n"
    second = b"int upper_fn(void) { return 2; }\n"
    nfc = b"int nfc_fn(void) { return 3; }\n"
    nfd = b"int nfd_fn(void) { return 4; }\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.c", first)
        zf.writestr("A.c", second)
        zf.writestr("caf\u00e9.c", nfc)
        zf.writestr("cafe\u0301.c", nfd)
    project = stage([UploadedItem("case_uni.zip", buf.getvalue())])
    try:
        assert [f.display_path for f in project.files] == ["a.c", "caf\u00e9.c"]
        assert project.files[0].disk_path.read_bytes() == first
        assert project.files[1].disk_path.read_bytes() == nfc
        assert sum(1 for s in project.skipped if s.category == "duplicate") == 2
        assert len({f.disk_path.resolve() for f in project.files}) == 2
    finally:
        project.cleanup()


# ---- M-2: cumulative extraction accounting -------------------------------------------------
def _make_crc_failing_zip(entries):
    """Build a ZIP where ``entries`` is a list of (name, bytes, corrupt_bool)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data, _ in entries:
            zf.writestr(name, data)
    raw = buf.getvalue()
    for idx, (_, _, corrupt) in enumerate(entries):
        if corrupt:
            raw = _corrupt_nth_member_crc(raw, idx)
    return raw


def test_m2_multiple_crc_failing_members_exhaust_cumulative_budget():
    chunk = b"int f(void) { return 1; }\n" * 4000     # ~100 KB each
    raw = _make_crc_failing_zip([
        ("bad1.c", chunk, True),
        ("bad2.c", chunk, True),
        ("bad3.c", chunk, True),
        ("ok_never_reached.c", C_SRC, False),
    ])
    limits = lim(extracted=250_000, source=500_000, ratio=500)
    project = stage([UploadedItem("crc_bomb.zip", raw)], limits)
    try:
        assert not project.files
        assert any("Total extracted size limit reached" in e for e in project.errors)
        assert not list(project.workspace.rglob("*.c"))
    finally:
        project.cleanup()


def test_m2_mixed_successful_and_failed_members_charge_failed_bytes():
    valid_a = b"int a(void) { return 1; }\n" * 1000    # 26 KB
    bad_b = b"int b(void) { return 2; }\n" * 2000      # 52 KB (corrupt CRC)
    valid_c = b"int c(void) { return 3; }\n" * 1000    # 26 KB -> 26 + 52 + 26 = 104 KB > 90 KB
    raw = _make_crc_failing_zip([
        ("a.c", valid_a, False),
        ("b.c", bad_b, True),
        ("c.c", valid_c, False),
    ])
    limits = lim(extracted=90_000, source=500_000, ratio=500)
    project = stage([UploadedItem("mixed.zip", raw)], limits)
    try:
        assert [f.display_path for f in project.files] == ["a.c"]
        assert any("Total extracted size limit reached" in e for e in project.errors)
        assert not list(project.workspace.rglob("b.c"))
        assert not list(project.workspace.rglob("c.c"))
    finally:
        project.cleanup()


def test_m2_failed_member_followed_by_member_within_remaining_budget():
    bad_a = b"int a(void) { return 1; }\n" * 1000      # 26 KB (corrupt CRC)
    valid_b = b"int b(void) { return 2; }\n" * 1000    # 26 KB -> total 52 KB <= 60 KB
    raw = _make_crc_failing_zip([
        ("a.c", bad_a, True),
        ("b.c", valid_b, False),
    ])
    limits = lim(extracted=60_000, source=500_000, ratio=500)
    project = stage([UploadedItem("rec.zip", raw)], limits)
    try:
        assert [f.display_path for f in project.files] == ["b.c"]
        assert not project.errors
    finally:
        project.cleanup()


def test_m2_exact_cumulative_limit_and_one_byte_over_limit_cleanup():
    p1 = b"int p1(void) { return 1; }\n"
    p2 = b"int p2(void) { return 2; }\n"
    data = make_zip({"p1.c": p1, "p2.c": p2})
    exact = len(p1) + len(p2)

    ok_proj = stage([UploadedItem("exact.zip", data)], lim(extracted=exact))
    try:
        assert sorted(f.display_path for f in ok_proj.files) == ["p1.c", "p2.c"]
        assert not ok_proj.errors
    finally:
        ok_proj.cleanup()

    over_proj = stage([UploadedItem("over.zip", data)], lim(extracted=exact - 1))
    try:
        assert [f.display_path for f in over_proj.files] == ["p1.c"]
        assert any("Total extracted size limit reached" in e for e in over_proj.errors)
        assert not list(over_proj.workspace.rglob("p2.c"))
        assert over_proj.files[0].disk_path.read_bytes() == p1
    finally:
        over_proj.cleanup()
