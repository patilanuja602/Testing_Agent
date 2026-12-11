"""Cross-tool comparison of the counting convention (docs/CONVENTION_COMPARISON.md is written from this table).

Columns: this engine | v4 engine (vendored Lizard-based token reader) | GCC CFG (E-N+2 on gimple) | Clang CFG (all blocks, reachable only).
The numbers are what the tools REALLY produced when this table was created; every difference has a reason below.  The two CFG columns
need gcc / clang binaries (tests skip visibly without them).  The company's own complexity tool is NOT in this table: its reports were not
available (use scripts/compare_with_report.py)."""
import shutil
from pathlib import Path

import pytest

from core.complexity import BuildSettings, ComplexityEngine
from core.complexity.backend import AppBackend
from models.analysis_result import Language, StagedFile
from tests import oracle_cfg, oracle_clang_cfg

EX = Path(__file__).parent / "convention_examples"

# name: (this, v4/Lizard, GCC, Clang(all, reachable), reason)
C_TABLE = {
    "k_for": (2, 2, 2, (2, 2), "all tools agree"),
    "k_while": (2, 2, 2, (2, 2), "all tools agree"),
    "k_do_while": (2, 2, 2, (2, 2), "all tools agree"),
    "k_do_while_zero": (1, 2, 1, (1, 1), "do{}while(0) runs once: not a loop; token readers count the keyword"),
    "k_for_forever": (3, 3, 2, (2, 2), "DECISION: for(;;) has no condition, so no branch exists in a CFG; this engine counts every loop statement"),
    "k_while_one": (3, 3, 2, (2, 2), "DECISION: constant-true loop condition is pruned by CFGs; counted here"),
    "k_switch": (4, 4, 4, (4, 4), "one per case label"),
    "k_switch_stacked": (4, 4, 2, (4, 4), "stacked labels each count (Clang's CFG agrees; GCC merges the edges to one block)"),
    "k_switch_default_only": (1, 1, 1, (1, 1), "default adds nothing"),
    "k_and_in_if": (3, 3, 3, (3, 3), "all tools agree"),
    "k_or_in_if": (3, 3, 3, (3, 3), "all tools agree"),
    "k_and_value": (2, 2, 3, (2, 2), "logical value outside a condition: one per operator; GCC's gimple adds a branch for the materialised value"),
    "k_ternary": (2, 2, 2, (2, 2), "all tools agree"),
    "k_macro_min": (2, 1, 2, (2, 2), "macro expanded here and in compilers; the token reader cannot see inside MIN"),
    "k_macro_stmt": (2, 1, 2, (2, 2), "project macro containing if; do{}while(0) wrapper adds nothing"),
    "k_assert": (1, 1, 1, (3, 2), "DECISION: assert (system macro) is not counted here; Clang's CFG counts the if it expands to (+1)"),
    "k_assert_and": (1, 2, 2, (4, 2), "DECISION: assert's argument is inside a system macro: not counted here; token reader counts the written &&"),
    "k_if_zero": (2, 2, 1, (1, 1), "DECISION: constant condition: counted syntactically here; CFGs prune the dead branch"),
    "k_if_one": (2, 2, 1, (1, 1), "DECISION: constant condition: counted syntactically here; CFGs prune the dead branch"),
    "k_ifdef": (1, 2, 1, (1, 1), "#ifdef is not a decision and only the active branch exists (feature undefined); Lizard counts the directive"),
}
CPP_TABLE = {
    "c_lambda": (1, 1, 1, (1, 1), "the lambda is its own entry"),
    "c_lambda::(lambda at line 4)": (2, 2, None, None, "own entry: 1 + if (CFG tools list it under another name)"),
    "c_if_constexpr": (3, 3, 2, (2, 2), "DECISION: pattern-level (if constexpr + inner if); CFGs describe the instantiation c_if_constexpr<int>"),
    "c_template_plain": (2, 2, 2, (2, 2), "all tools agree"),
    "c_static_assert": (1, 2, 1, (1, 1), "static_assert is compile-time: its && is not a decision; token reader counts it"),
}


def engine(path, lang, flags=()):
    st = [StagedFile(path.name, path, lang, size=path.stat().st_size)]
    e = ComplexityEngine()
    e.begin_project(st, st, BuildSettings(user_flags=list(flags), explore_configurations=False))
    return {(f.function if "(lambda" in f.function else f.function.split("(")[0]): f.ccn for f in e.analyze_file(path, path.name, lang)[1]}


def lizard(path, cpp):
    return {f.name: f.cyclomatic_complexity for f in AppBackend().analyze_file(str(path), cpp=cpp).function_list}


@pytest.mark.parametrize("fname,lang,cpp,table", [("conv.c", Language.C, False, C_TABLE), ("conv.cpp", Language.CPP, True, CPP_TABLE)])
def test_this_engine_and_the_v4_token_engine_match_the_recorded_table(fname, lang, cpp, table):
    path = EX / fname
    mine = engine(path, lang, ["-UUTP_CONV_FEATURE"])
    lz = lizard(path, cpp)
    for name, (this, old, _g, _c, why) in table.items():
        assert mine[name] == this, (name, why)
        assert lz[name] == old, (name, "v4 engine", why)


@pytest.mark.skipif(not oracle_cfg.GCC, reason="gcc not installed")
def test_gcc_column_of_the_table():
    got = oracle_cfg.cfg_numbers(EX / "conv.c")
    for name, (_t, _l, g, _c, why) in C_TABLE.items():
        assert got[name] == g, (name, why)


@pytest.mark.skipif(not oracle_clang_cfg.CLANG, reason="clang not installed")
def test_clang_cfg_column_of_the_table():
    got = oracle_clang_cfg.cfg_numbers(EX / "conv.c")
    for name, (_t, _l, _g, c, why) in C_TABLE.items():
        assert got[name] == c, (name, why)
    gotpp = oracle_clang_cfg.cfg_numbers(EX / "conv.cpp", cpp=True)
    for name, (_t, _l, _g, c, why) in CPP_TABLE.items():
        if c is not None:
            key = name if name in gotpp else next(k for k in gotpp if k.split("<")[0] == name)   # instantiations are named f<int>
            assert gotpp[key] == c, (name, why)


def test_the_cfg_free_summary_of_differences_is_complete():
    """Every row where this engine differs from BOTH CFG tools must be a flagged DECISION (so none is hidden)."""
    for table in (C_TABLE, CPP_TABLE):
        for name, (this, _old, gcc, clang, why) in table.items():
            if clang is not None and this != clang[1] and this != clang[0]:
                assert "DECISION" in why, name
