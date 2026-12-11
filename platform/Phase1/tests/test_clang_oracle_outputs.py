"""The Clang CFG oracle must not write analyzer output (``<stem>.plist``) into the project tree.

`clang --analyze` writes a plist report into the current directory unless told otherwise; v5.2 ran it in the project
root, so conv.plist / core.plist appeared there and ended up in the release ZIP.
"""
import subprocess
from pathlib import Path

import pytest

from tests import oracle_clang_cfg

ROOT = Path(__file__).resolve().parent.parent
EX = Path(__file__).parent / "convention_examples"
CORPUS = Path(__file__).parent / "corpus"
SKIP = {"venv", ".venv", "env", "__pycache__", ".git"}


def plists(root: Path = ROOT):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*.plist") if not SKIP & set(p.relative_to(root).parts))


def _spy_run(monkeypatch, calls, exc=None):
    def fake_run(cmd, **kw):
        calls.append((cmd, kw))
        if exc:
            raise exc
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
    monkeypatch.setattr(oracle_clang_cfg, "CLANG", "clang-fake")
    monkeypatch.setattr(oracle_clang_cfg.subprocess, "run", fake_run)


def test_oracle_directs_the_analyzer_output_into_a_temporary_directory_that_is_removed(monkeypatch):
    """Runs without clang: a stand-in for subprocess.run records exactly how the analyzer is invoked."""
    calls = []
    _spy_run(monkeypatch, calls)
    monkeypatch.chdir(ROOT)

    oracle_clang_cfg.cfg_numbers(EX / "conv.c")
    oracle_clang_cfg.cfg_numbers(EX / "conv.cpp", cpp=True)

    assert len(calls) == 2
    for cmd, kw in calls:
        assert "--analyze" in cmd and "-o" in cmd
        out = Path(cmd[cmd.index("-o") + 1])
        assert out.is_absolute() and out.suffix == ".plist"                     # absolute path of the report ...
        assert ROOT not in out.parents and out.parent != ROOT                   # ... outside the project tree
        assert not out.parent.exists()                                          # ... and its directory is removed afterwards


def test_oracle_keeps_the_callers_working_directory_and_passes_flags_unchanged(monkeypatch):
    """Relative flags (-Iinclude, -include config.h) must keep resolving against the caller's directory."""
    calls = []
    _spy_run(monkeypatch, calls)
    flags = ["-Iinclude", "-include", "config.h"]
    oracle_clang_cfg.cfg_numbers(Path("rel/src.c"), flags=flags)
    (cmd, kw), = calls
    assert not kw.get("cwd")                                                    # no cwd argument: the working directory is inherited
    assert cmd[cmd.index("-Iinclude"):cmd.index("-Iinclude") + 3] == flags
    assert cmd[-1] == str(Path("rel/src.c"))                                    # a relative source path is passed as given


def test_oracle_removes_its_temporary_directory_when_the_subprocess_raises(monkeypatch):
    calls = []
    _spy_run(monkeypatch, calls, exc=OSError("simulated failure"))
    with pytest.raises(OSError):
        oracle_clang_cfg.cfg_numbers(EX / "conv.c")
    out = Path(calls[0][0][calls[0][0].index("-o") + 1])
    assert not out.parent.exists()


@pytest.mark.skipif(not oracle_clang_cfg.CLANG, reason="clang not installed")
def test_running_the_clang_oracle_creates_no_plist_in_the_project_tree(monkeypatch):
    monkeypatch.chdir(ROOT)                                                     # worst case: the old behaviour wrote here
    before = plists()
    oracle_clang_cfg.cfg_numbers(EX / "conv.c")
    oracle_clang_cfg.cfg_numbers(CORPUS / "c" / "core.c")
    assert plists() == before
    assert not list(ROOT.glob("*.plist")) and not list(Path.cwd().glob("*.plist"))


@pytest.mark.skipif(not oracle_clang_cfg.CLANG, reason="clang not installed")
def test_the_clang_oracle_still_returns_numbers():
    """The output redirection must not change what the oracle returns."""
    got = oracle_clang_cfg.cfg_numbers(EX / "conv.c")
    assert got and all(isinstance(v, tuple) and len(v) == 2 for v in got.values())


@pytest.mark.skipif(not oracle_clang_cfg.CLANG, reason="clang not installed")
def test_clang_oracle_resolves_relative_include_flags_against_the_callers_directory(tmp_path, monkeypatch):
    """A source that needs `-Iinclude` AND `-include config.h` (relative to the caller's directory) must still be analysed
    while the plist goes to the temporary directory."""
    (tmp_path / "include").mkdir()
    (tmp_path / "include" / "limits_cfg.h").write_text("#define LIMIT 10\n")
    (tmp_path / "config.h").write_text("#define FEATURE 1\n")
    (tmp_path / "src.c").write_text('#include "limits_cfg.h"\n'
                                   "int f(int a) {\n#if FEATURE\n  if (a > LIMIT) { return 1; }\n#endif\n  return 0;\n}\n")
    monkeypatch.chdir(tmp_path)
    got = oracle_clang_cfg.cfg_numbers(Path("src.c"), flags=["-Iinclude", "-include", "config.h"])
    assert got["f"] == (2, 2)                                                   # one decision: it only exists if the flags resolved
    assert not list(tmp_path.glob("*.plist")) and not list(ROOT.glob("*.plist"))
