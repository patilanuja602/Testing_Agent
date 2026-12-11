"""Build-configuration handling of the compiler-aware engine.

The hand-derived numbers below are the complexity of the code ONE configuration compiles.  Two independent
references are used: (1) the derivation itself (each expected value is explained next to it), and (2) GCC's
preprocessor (``gcc -E -P -D...``: macros expanded, inactive branches removed), whose output is then analysed
by the same engine - it must give the same numbers as analysing the original with the same ``-D`` flags.
The GCC comparison is skipped (visibly) only when gcc is not installed.
"""
import shutil
import subprocess

import pytest

from core.complexity import BuildSettings, ComplexityEngine
from models.analysis_result import Language, StagedFile
from tests.helpers import FIXTURES

GCC = shutil.which("gcc")
SOURCE = FIXTURES / "c" / "config_variants.c"

# function -> {configuration: complexity of the code that configuration compiles}
EXPECTED = {
    "mode_select": {"none": 2, "MODE_FAST": 3},    # none: 1 + if(x>5); MODE_FAST: 1 + if(x>10) + if(x>20)
    "feature":     {"none": 1, "FEATURE_X": 2},    # FEATURE_X adds one if
    "use_clamp":   {"none": 3, "MODE_FAST": 3},    # CLAMP expands to two ?: -> 1 + 2, in every configuration
    "checked":     {"none": 1, "SAFE": 2},         # CHK expands to `if (!(a)) return -1;` only with SAFE
    "pick":        {"none": 2, "USE_A": 2},        # none: 1 + ?: ; USE_A: 1 + if  (two different bodies, same value)
    "dead_code":   {"none": 1, "MODE_FAST": 1},    # the #if 0 region is not compiled
}
CONFIGS = {"none": [], "MODE_FAST": ["-DMODE_FAST"], "FEATURE_X": ["-DFEATURE_X"], "SAFE": ["-DSAFE"],
           "USE_A": ["-DUSE_A"], "all": ["-DMODE_FAST", "-DFEATURE_X", "-DSAFE", "-DUSE_A"]}


def analyse(path, flags=None, language=Language.C):
    staged = StagedFile(path.name, path, language, size=path.stat().st_size)
    engine = ComplexityEngine()
    engine.begin_project([staged], [staged], BuildSettings(user_flags=list(flags), explore_configurations=False) if flags is not None else None)
    return engine.analyze_file(path, path.name, language)


@pytest.mark.parametrize("function", sorted(EXPECTED))
def test_each_configuration_matches_the_hand_derived_value(function):
    for name, ccn in EXPECTED[function].items():
        _, funcs = analyse(SOURCE, CONFIGS[name])
        got = [f.ccn for f in funcs if f.function == function]
        assert got == [ccn], (function, name, got)


@pytest.mark.skipif(not GCC, reason="gcc not installed: comparison with gcc -E skipped")
@pytest.mark.parametrize("function", sorted(EXPECTED))
def test_engine_equals_analysis_of_the_gcc_preprocessed_source(tmp_path, function):
    for name, ccn in EXPECTED[function].items():
        out = subprocess.run([GCC, "-E", "-P", *CONFIGS[name], str(SOURCE)], capture_output=True, text=True, check=True).stdout
        pre = tmp_path / f"pre_{name}.c"
        pre.write_text(out)
        _, funcs = analyse(pre, [])
        assert [f.ccn for f in funcs if f.function == function] == [ccn], (function, name)


def test_unknown_build_reports_configuration_dependent_functions_as_separate_rows():
    fr, funcs = analyse(SOURCE)             # no build information at all
    assert "unknown build configuration" in fr.build_basis and fr.status.value == "Warning"
    by = {}
    for f in funcs:
        by.setdefault(f.function, []).append((f.ccn, f.configuration))
    assert sorted(c for c, _ in by["mode_select"]) == [2, 3]            # NOT one merged/union value
    assert sorted(c for c, _ in by["feature"]) == [1, 2]
    assert sorted(c for c, _ in by["checked"]) == [1, 2]
    assert [c for c, _ in by["use_clamp"]] == [3] and [c for c, _ in by["dead_code"]] == [1]
    assert [c for c, _ in by["pick"]] == [2]                              # identical in both: one row
    for f in funcs:
        if len(by[f.function]) > 1:
            assert any("Configuration-dependent" in w for w in f.warnings) and f.analysis_status.value == "Warning"


def test_known_build_configuration_is_one_configuration_and_never_explored():
    fr, funcs = analyse(SOURCE, ["-DMODE_FAST"])
    assert fr.configurations == ["user flags"] and "unknown" not in fr.build_basis
    assert sorted((f.function, f.ccn) for f in funcs if f.function in ("mode_select", "feature")) == [("feature", 1), ("mode_select", 3)]


def test_every_configuration_of_the_fixture_is_valid_c():
    if not GCC:
        pytest.skip("gcc not installed")
    for name, flags in CONFIGS.items():
        subprocess.run([GCC, "-std=gnu11", "-fsyntax-only", *flags, str(SOURCE)], check=True, capture_output=True)
