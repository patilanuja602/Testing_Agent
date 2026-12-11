"""Two groups (both always run; the analysis core is part of this repository):

1. ADAPTER tests: use an injected fake backend to verify how OUR adapter maps
   analysis-core objects. They say nothing about the core's correctness.
2. REAL core tests: verify function detection, names, line numbers and complexity
   of the bundled core against hand-derived expectations in fixtures/expected.json.

The Python fixtures are kept on purpose: Python is not enabled in the application in this
release, but the core's Python support must keep working so it can be enabled later.
"""
import sys

import pytest

from core.complexity import ENGINE_NAME, ComplexityEngine
from core.complexity.clang_backend import RawFunction, UnitResult
from models.analysis_result import AnalysisStatus, Language
from tests.helpers import FIXTURES, load_manifest, marker_lines


# ------------------------------------------------------------------ adapter tests
def raw(name="f", ccn=3, start=1, end=4, file=None, **kw):
    return RawFunction(name=name, signature=kw.get("signature", f"{name}()"), kind=kw.get("kind", "function"),
                       file=file, language=kw.get("language", "C"), start_line=start, end_line=end, start_col=1,
                       start_offset=start * 10, end_offset=end * 10, cyclomatic_complexity=ccn,
                       nloc=kw.get("nloc", 3), token_count=kw.get("tokens", 10), parameter_count=kw.get("params", 0),
                       warnings=kw.get("warnings", []), withheld=kw.get("withheld", False))


class FakeParser:
    """Stands in for the libclang parse: verifies how OUR adapter maps backend objects."""
    def __init__(self, functions=None, fatal=None, includes=(), missing=()):
        self.functions, self.fatal, self.includes, self.missing = functions or [], fatal, includes, missing

    def __call__(self, path, language, args, project):
        for f in self.functions:
            f.file = path
        return UnitResult(main_file=path, language=language, args=list(args), functions=list(self.functions),
                          fatal=self.fatal, includes=list(self.includes), missing_includes=list(self.missing))


def engine_for(parser):
    return ComplexityEngine(parser)


def test_adapter_maps_all_fields(tmp_path):
    src = tmp_path / "a.c"; src.write_text("int f(void) {\n  return 0;\n}\n")
    fr, funcs = engine_for(FakeParser([raw("f", 7, 1, 3, nloc=3, params=1, tokens=9, signature="f(int)")])).analyze_file(src, "dir/a.c", Language.C)
    f = funcs[0]
    assert (f.file, f.function, f.ccn, f.start_line, f.end_line, f.nloc, f.parameters, f.token_count) == \
           ("dir/a.c", "f", 7, 1, 3, 3, 1, 9)
    assert f.language == "C" and f.engine == ENGINE_NAME and f.analysis_status is AnalysisStatus.SUCCESS
    assert f.signature == "f(int)" and f.function_id == "dir/a.c|C|f(int)" and f.kind == "function"
    assert fr.function_count == 1 and "unknown build configuration" in fr.build_basis


def test_adapter_withheld_value_is_none_with_a_warning_and_partial_file(tmp_path):
    src = tmp_path / "a.c"; src.write_text("int f(void){return 0;}\n")
    fn = raw(ccn=None, withheld=True, warnings=["Complexity withheld: demo"])
    fr, funcs = engine_for(FakeParser([fn])).analyze_file(src, "a.c", Language.C)
    assert funcs[0].ccn is None and funcs[0].analysis_status is AnalysisStatus.WARNING
    assert fr.status is AnalysisStatus.PARTIAL


def test_adapter_flags_missing_complexity_without_a_reason(tmp_path):
    src = tmp_path / "a.c"; src.write_text("int f(void){return 0;}\n")
    _, funcs = engine_for(FakeParser([raw(ccn=None)])).analyze_file(src, "a.c", Language.C)
    assert funcs[0].ccn is None and funcs[0].analysis_status is AnalysisStatus.WARNING


def test_adapter_file_failure_is_reported_not_hidden(tmp_path):
    src = tmp_path / "boom.c"; src.write_text("int f(void){return 0;}\n")
    fr, funcs = engine_for(FakeParser(fatal="The compiler front-end could not parse this file")).analyze_file(src, "proj/boom.c", Language.C)
    assert fr.status is AnalysisStatus.FAILED and funcs == []
    assert "could not parse" in fr.error and str(tmp_path) not in fr.error     # no internal path leaked


def test_adapter_warns_when_nothing_detected(tmp_path):
    src = tmp_path / "decl.c"; src.write_text("int f(void);\nextern int x;\n")
    fr, funcs = engine_for(FakeParser([])).analyze_file(src, "decl.c", Language.C)
    assert funcs == [] and fr.status is AnalysisStatus.WARNING and fr.warnings


def test_adapter_overloads_are_shown_with_their_signature_and_get_distinct_ids(tmp_path):
    src = tmp_path / "c.cpp"; src.write_text("x\n")
    fns = [raw("Calculator::add", 1, 1, 1, signature="Calculator::add(int, int)", language="C++"),
           raw("Calculator::add", 1, 2, 2, signature="Calculator::add(double, double)", language="C++")]
    _, funcs = engine_for(FakeParser(fns)).analyze_file(src, "c.cpp", Language.CPP)
    assert [f.function for f in funcs] == ["Calculator::add(int, int)", "Calculator::add(double, double)"]
    assert len({f.function_id for f in funcs}) == 2


def test_adapter_unique_names_keep_the_plain_readable_name(tmp_path):
    src = tmp_path / "c.cpp"; src.write_text("x\n")
    _, funcs = engine_for(FakeParser([raw("ns::f", signature="ns::f(int)", language="C++")])).analyze_file(src, "c.cpp", Language.CPP)
    assert funcs[0].function == "ns::f" and funcs[0].long_name == "ns::f(int)"


# ------------------------------------------------------------------ real engine tests
@pytest.fixture
def real_engine():
    return ComplexityEngine()


def test_engine_identity_and_compiler_version(real_engine):
    assert real_engine.name == ENGINE_NAME
    assert real_engine.version.startswith("2.0.0 (libclang 18.")


def _short(function):
    base = function if "(lambda" in function else function.split("(")[0]
    return base.split("::")[-1]


def _expected_cases():
    cases = []
    for entry in load_manifest()["files"]:
        for fx in entry["functions"]:
            cases.append((entry, fx))
    return cases


def _analyze(engine, entry):
    path = FIXTURES / entry["file"]
    return path, *engine.analyze_file(path, entry["file"], Language(entry["language"]))


def test_real_detects_every_fixture_function_with_names_and_lines(real_engine):
    for entry in load_manifest()["files"]:
        if entry["language"] not in ("C", "C++"):       # Python fixtures are checked against the vendored core below
            continue
        path, file_result, funcs = _analyze(real_engine, entry)
        markers = marker_lines(path)
        assert file_result.status is not AnalysisStatus.FAILED, entry["file"]
        found = {}
        for f in funcs:
            found.setdefault((_short(f.function), f.start_line), f)
        for fx in entry["functions"]:
            start, end = markers[fx["id"]]
            hit = found.get((fx["name"], start))
            assert hit is not None, f"{entry['file']}: {fx['id']} not detected at line {start}; got {sorted(found)}"
            assert hit.file == entry["file"]
            assert hit.end_line == end, f"{fx['id']}: end line {hit.end_line} != {end}"


def test_real_complexity_matches_hand_derived_values(real_engine):
    mismatches = []
    for entry in load_manifest()["files"]:
        if entry["language"] not in ("C", "C++"):       # Python fixtures are checked against the vendored core below
            continue
        path, _, funcs = _analyze(real_engine, entry)
        markers = marker_lines(path)
        by_start = {f.start_line: f for f in funcs}
        for fx in entry["functions"]:
            if not fx["strict"]:
                continue
            f = by_start.get(markers[fx["id"]][0])
            if f is None or f.ccn != fx["ccn"]:
                mismatches.append((entry["file"], fx["id"], fx["ccn"], None if f is None else f.ccn))
    assert not mismatches, f"CCN differs from hand-derived expectation (investigate fixture OR convention): {mismatches}"


def test_real_parameter_counts(real_engine):
    entry = next(e for e in load_manifest()["files"] if e["file"] == "c/constructs.c")
    path, _, funcs = _analyze(real_engine, entry)
    markers = marker_lines(path)
    by_start = {f.start_line: f for f in funcs}
    for fx in entry["functions"]:
        assert by_start[markers[fx["id"]][0]].parameters == fx["params"], fx["id"]


def test_real_macro_contributions_are_visible_as_notes(real_engine):
    for entry in load_manifest()["files"]:
        path, file_result, funcs = _analyze(real_engine, entry)
        markers = marker_lines(path)
        by_start = {f.start_line: f for f in funcs}
        for fx in entry["functions"]:
            keyword = fx.get("expect_note")
            if not keyword:
                continue
            f = by_start.get(markers[fx["id"]][0])
            assert f is not None, fx["id"]
            assert any(keyword.lower() in n.lower() for n in f.notes), (fx["id"], f.notes)


def test_vendored_core_still_handles_the_python_fixtures():
    """Python is not enabled in the application; the vendored token core (kept for the independent function
    inventory cross-check and for a future Python backend) must keep giving the hand-derived values."""
    from core.complexity.backend import AppBackend
    for entry in load_manifest()["files"]:
        if entry["language"] != "Python" or tuple(entry.get("min_python", (0, 0))) > sys.version_info[:2]:
            continue
        path = FIXTURES / entry["file"]
        markers = marker_lines(path)
        by_start = {f.start_line: f for f in AppBackend().analyze_file(str(path)).function_list}
        for fx in entry["functions"]:
            if fx["strict"]:
                assert by_start[markers[fx["id"]][0]].cyclomatic_complexity == fx["ccn"], (entry["file"], fx["id"])
