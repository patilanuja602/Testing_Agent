"""Phase 1 accuracy corpus: expected inventory, signature, location and CCN (hand-derived, see
tests/corpus/expected.py) checked against the compiler-aware engine, and the same functions checked against an
independent mathematical oracle: McCabe's E - N + 2 on GCC's control-flow graph (tests/oracle_cfg.py)."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from core.complexity import BuildSettings, ComplexityEngine
from models.analysis_result import Language
from tests.corpus.expected import C_CORE, CPP_CORE, VALUE_CTX
from tests.oracle_cfg import GCC, GPP, cfg_numbers

CORPUS = Path(__file__).parent / "corpus"
HAVE_GCC = bool(GCC and GPP)


def markers(path: Path):
    start, end = {}, {}
    for n, line in enumerate(path.read_text().splitlines(), 1):
        m = re.search(r"/\* S/E (.+?) \*/", line)
        if m:
            start.setdefault(m.group(1), []).append(n)
            end.setdefault(m.group(1), []).append(n)
            continue
        m = re.search(r"/\* S (.+?) \*/", line)
        if m:
            start.setdefault(m.group(1), []).append(n)
        m = re.search(r"/\* E (.+?) \*/", line)
        if m:
            end.setdefault(m.group(1), []).append(n)
    return start, end


def run(path: Path, language: Language, flags=None):
    from models.analysis_result import StagedFile
    st = [StagedFile(path.name, path, language, size=path.stat().st_size)]
    engine = ComplexityEngine()
    engine.begin_project(st, st, BuildSettings(user_flags=list(flags or []), explore_configurations=False))
    return engine.analyze_file(path, path.name, language)


def expected_rows(path: Path, cases):
    start, end = markers(path)
    seen = {}
    rows = []
    for c in cases:
        k = seen.get(c.marker, 0)
        seen[c.marker] = k + 1
        s = start[c.marker][min(k, len(start[c.marker]) - 1)] + c.start_delta
        e = end[c.marker][min(k, len(end[c.marker]) - 1)]
        rows.append((c, s, e))
    return rows, start


def resolve_signature(c, s, rows_by_marker):
    parent = rows_by_marker.get(c.parent)
    return c.signature.format(self=s, parent=parent if parent else 0)


CASES = {"c/core.c": (Language.C, C_CORE), "cpp/core.cpp": (Language.CPP, CPP_CORE)}


@pytest.mark.parametrize("rel", sorted(CASES))
def test_inventory_signature_location_and_ccn_match_the_hand_derivation(rel):
    language, cases = CASES[rel]
    path = CORPUS / rel
    # UTP_NEVER_DEFINED is pinned as undefined by an explicit -U (a decision, not missing information)
    file_result, funcs = run(path, language, ["-UUTP_NEVER_DEFINED"])
    assert file_result.status.value == "Successful", file_result.warnings
    rows, _ = expected_rows(path, cases)
    parent_start = {c.marker: s for c, s, _ in rows}
    want = sorted((s, e, resolve_signature(c, s, parent_start), c.ccn, c.kind) for c, s, e in rows)
    got = sorted((f.start_line, f.end_line, f.signature, f.ccn, f.kind) for f in funcs)
    assert got == want                                    # exact inventory: nothing missing, nothing extra
    assert len({f.function_id for f in funcs}) == len(funcs)       # identities are unique
    assert all(not f.warnings for f in funcs)


def test_every_corpus_file_is_valid_code():
    if not HAVE_GCC:
        pytest.skip("gcc/g++ not installed")
    subprocess.run([GCC, "-std=gnu17", "-fsyntax-only", str(CORPUS / "c/core.c")], check=True, capture_output=True)
    for name in ("core.cpp", "exceptions.cpp"):
        subprocess.run([GPP, "-std=gnu++20", "-fsyntax-only", str(CORPUS / "cpp" / name)], check=True, capture_output=True)


@pytest.mark.skipif(not HAVE_GCC, reason="gcc/g++ not installed: CFG oracle unavailable")
@pytest.mark.parametrize("rel", sorted(CASES))
def test_engine_equals_mccabe_E_minus_N_plus_2_on_gcc_cfg(rel):
    """Independent oracle.  Where GCC's graph is not comparable the case says why (oracle_na) - and then the
    hand derivation alone is the reference."""
    language, cases = CASES[rel]
    path = CORPUS / rel
    cfg = cfg_numbers(path, cpp=language is Language.CPP)
    _, funcs = run(path, language)
    by_marker = {c.marker: c for c in cases}
    checked = 0
    rows, _ = expected_rows(path, cases)
    ccn_by_start = {(f.start_line, f.kind): f.ccn for f in funcs}
    for c, s, e in rows:
        if c.oracle_symbol is None or c.oracle_na:
            assert c.oracle_na, f"{c.marker}: a case without oracle must say why"
            if c.oracle_symbol and c.oracle_na == VALUE_CTX:
                # the documented difference is exactly +1 for the one value-context logical expression
                assert cfg[c.oracle_symbol] == c.ccn + 1, c.marker
            continue
        assert c.oracle_symbol in cfg, f"{c.oracle_symbol} not emitted by gcc"
        assert cfg[c.oracle_symbol] == c.ccn, f"hand derivation of {c.marker} disagrees with GCC's CFG"
        checked += 1
    # every function the engine reported that has an oracle must equal it
    assert checked >= (25 if rel.startswith("c/") else 22)
    for c, s, e in rows:
        if c.oracle_symbol and not c.oracle_na:
            assert ccn_by_start[(s, c.kind)] == cfg[c.oracle_symbol], (c.marker, ccn_by_start[(s, c.kind)], cfg[c.oracle_symbol])


EXCEPTIONS = [  # (marker, signature, ccn, derivation)
    ("ex_single_catch", "ex_single_catch(int)", 2, "1 + catch"),
    ("ex_two_catches_and_if", "ex_two_catches_and_if(int)", 4, "1 + if + catch(int) + catch(...)"),
    ("ex_nested_try", "ex_nested_try(int)", 3, "1 + inner catch + outer catch (try and throw are not decisions)"),
    ("ex_throw_only", "ex_throw_only(int)", 1, "throw is not a decision"),
    ("Guarded::Guarded", "Guarded::Guarded(int)", 3, "1 + ?: in the initialiser list + catch of the function-try-block"),
]


def test_exception_handling_each_catch_clause_is_one_decision():
    path = CORPUS / "cpp/exceptions.cpp"
    file_result, funcs = run(path, Language.CPP)
    start, end = markers(path)
    want = sorted((start[m][0], end[m][0], sig, ccn) for m, sig, ccn, _ in EXCEPTIONS)
    assert sorted((f.start_line, f.end_line, f.signature, f.ccn) for f in funcs) == want
    assert file_result.status.value == "Successful"


# ----------------------------------------------------------------------------- Clang's own CFG (evidence for the architecture decision)
from tests.oracle_clang_cfg import CLANG, cfg_numbers as clang_cfg  # noqa: E402

CLANG_DEVIATIONS = {     # simple name -> why Clang's per-instantiation / pruned CFG differs from the documented convention
    "c_infinite_loop": "for(;;) has no condition: Clang's CFG has no branch for it (2); the convention counts every loop statement (3)",
    "kind_of": "Clang builds the CFG of the INSTANTIATION kind_of<int>: the discarded if-constexpr branch is gone (2); the convention counts the template as written (3)",
    "all_true": "instantiation: the fold is expanded to one && per pack element; the convention counts the operator written once",
}


@pytest.mark.skipif(not CLANG, reason="clang binary not installed: Clang-CFG comparison skipped (not needed by the application)")
@pytest.mark.parametrize("rel", sorted(CASES))
def test_ast_engine_equals_mccabe_on_clangs_own_cfg_except_documented_convention_differences(rel):
    """What would a native Clang-CFG helper add?  Compare E-N+2 on Clang's CFG with the hand-derived/AST values."""
    language, cases = CASES[rel]
    path = CORPUS / rel
    cfg = clang_cfg(path, cpp=language is Language.CPP)
    names = [c.signature.split("(")[0].split("<")[0].split("::")[-1] for c in cases if c.kind not in ("lambda",)]
    compared, deviating = 0, []
    for c in cases:
        if c.kind == "lambda":
            continue
        simple = c.signature.split("(")[0].split("<")[0].split("::")[-1]
        if names.count(simple) != 1 or simple not in cfg and c.signature.split("(")[0] not in cfg:
            continue                                                 # overloads/ctors share names in the dump: not comparable by name
        value = cfg.get(simple) or cfg.get(c.signature.split("(")[0])
        if simple in CLANG_DEVIATIONS:
            assert value[1] != c.ccn, simple                         # the documented difference really exists
            deviating.append(simple)
            continue
        assert value == (c.ccn, c.ccn), (c.signature, value, c.ccn)   # all-blocks and reachable-only both equal
        compared += 1
    assert compared >= (24 if rel.startswith("c/") else 14), compared
    # logical expressions used as values: Clang's source-level CFG agrees with the convention (GCC's gimple does not)
    if rel.startswith("cpp/"):
        assert cfg["operator=="] == (2, 2) and cfg["alt_tokens"] == (3, 3) and cfg["operator bool"] == (2, 2)
