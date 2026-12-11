"""Project-level accuracy: headers shared by several translation units, identity, build information,
include resolution, unresolved headers, vendor syntax, malformed input, performance.
Every expected value is derived by hand (the derivation is in the comment next to it)."""
import json
import time

import pytest

from models.analysis_result import AnalysisStatus, Language
from services.project_processor import run_source_analysis
from services.source_upload import UploadedItem, stage_uploads
from tests.helpers import SMALL_LIMITS, make_zip

BOTH = [Language.C, Language.CPP]


def analyse(entries, *, flags="", langs=BOTH, select=None):
    project = stage_uploads([UploadedItem("p.zip", make_zip(entries))], SMALL_LIMITS)
    try:
        paths = select if select is not None else {f.display_path for f in project.files}
        return run_source_analysis(project, project_name="P", selected_paths=paths, selected_languages=langs,
                                   build_flags=flags)
    finally:
        project.cleanup()


def rows(run, file=None):
    return sorted((f.file, f.function, f.ccn, f.language) for f in run.functions if file in (None, f.file))


# ------------------------------------------------------------------------------------------ shared headers
HDR = b"#ifndef H_H\n#define H_H\nstatic inline int clampi(int v) { return v < 0 ? 0 : (v > 9 ? 9 : v); }\n#endif\n"   # 1 + 2 = 3


def test_header_included_by_many_sources_is_reported_once():
    run = analyse({"h.h": HDR,
                   "a.c": b'#include "h.h"\nint a(int x){ return clampi(x); }\n',
                   "b.c": b'#include "h.h"\nint b(int x){ if (x) return clampi(x); return 0; }\n',
                   "c.c": b'#include "h.h"\nint c(void){ return 0; }\n'})
    assert rows(run, "h.h") == [("h.h", "clampi", 3, "C")]                 # once, not three times
    assert rows(run) == [("a.c", "a", 1, "C"), ("b.c", "b", 2, "C"), ("c.c", "c", 1, "C"), ("h.h", "clampi", 3, "C")]
    note = next(f for f in run.functions if f.function == "clampi").notes
    assert any("3 translation units" in n for n in note)


def test_same_header_with_different_results_in_different_translation_units_gives_separate_labelled_rows():
    # tuning.h: with FAST (defined by a.c before the include) the function has one more decision than without.
    hdr = (b"#ifdef FAST\nstatic inline int f(int x) { if (x > 1) return 1; if (x > 2) return 2; return 0; }\n#else\n"
           b"static inline int f(int x) { if (x > 1) return 1; return 0; }\n#endif\n")
    run = analyse({"tuning.h": hdr,
                   "a.c": b'#define FAST 1\n#include "tuning.h"\nint a(int x){ return f(x); }\n',
                   "b.c": b'#include "tuning.h"\nint b(int x){ return f(x); }\n'},
                  flags="-DUTP_UNUSED")
    got = sorted((f.function, f.ccn, f.configuration) for f in run.functions if f.file == "tuning.h")
    assert [g[:2] for g in got] == [("f", 2), ("f", 3)]                    # 1+1 (b.c) and 1+2 (a.c): both reported
    assert len({f.function_id for f in run.functions if f.file == "tuning.h"}) == 2


def test_c_header_included_from_c_and_cpp_is_analysed_in_both_language_contexts():
    hdr = b"#ifdef __cplusplus\nextern \"C\" {\n#endif\nstatic inline int sat(int v) { return v > 100 ? 100 : v; }\n#ifdef __cplusplus\n}\n#endif\n"
    run = analyse({"sat.h": hdr, "m.c": b'#include "sat.h"\nint m(int x){ return sat(x); }\n',
                   "n.cpp": b'#include "sat.h"\nint n(int x){ return sat(x); }\n'})
    assert rows(run, "sat.h") == [("sat.h", "sat", 2, "C"), ("sat.h", "sat", 2, "C++")]
    assert len({f.function_id for f in run.functions if f.file == "sat.h"}) == 2


def test_duplicate_header_names_in_different_folders_are_different_functions():
    h1 = b"static inline int helper(int a) { return a ? 1 : 0; }\n"                    # 2
    h2 = b"static inline int helper(int a) { if (a) { if (a > 5) return 2; return 1; } return 0; }\n"   # 3
    run = analyse({"a/util.h": h1, "b/util.h": h2,
                   "a/a.c": b'#include "util.h"\nint fa(int x){ return helper(x); }\n',
                   "b/b.c": b'#include "util.h"\nint fb(int x){ return helper(x); }\n'})
    assert rows(run, "a/util.h") == [("a/util.h", "helper", 2, "C")]               # each source got ITS util.h
    assert rows(run, "b/util.h") == [("b/util.h", "helper", 3, "C")]
    ids = [f.function_id for f in run.functions if f.function == "helper"]
    assert len(set(ids)) == 2 and any("a/util.h" in i for i in ids) and any("b/util.h" in i for i in ids)


# ------------------------------------------------------------------------------------------ identity
def test_same_named_functions_in_different_files_and_overloads_never_collide():
    a = b"static int helper(int a) { return a ? 1 : 0; }\nint pub(int a) { return helper(a); }\n"
    b = b"static int helper(int a) { if (a) return 1; if (a > 3) return 2; return 0; }\nint pub2(int a) { return helper(a); }\n"
    run = analyse({"a.c": a, "b.c": b,
                   "o.cpp": b"struct Calc { int add(int a, int b) { return a && b; } double add(double a, double b) { return a > b ? a : b; } };\n"})
    ids = [f.function_id for f in run.functions]
    assert len(ids) == len(set(ids))
    helpers = sorted((f.file, f.ccn) for f in run.functions if f.function == "helper")
    assert helpers == [("a.c", 2), ("b.c", 3)]
    adds = sorted((f.function, f.ccn) for f in run.functions if f.function.startswith("Calc::add"))
    assert adds == [("Calc::add(double, double)", 2), ("Calc::add(int, int)", 2)]   # displayed distinctly


# ------------------------------------------------------------------------------------------ build information
DB_SRC = b"int f(int x) {\n#ifdef TURBO\n    if (x > 10) return 1;\n    if (x > 20) return 2;\n#endif\n    return x > 5 ? 3 : 0;\n}\n"


def test_compile_commands_json_selects_the_configuration_and_maps_original_paths():
    db = json.dumps([{"directory": "/home/dev/proj", "file": "/home/dev/proj/src/f.c",
                      "command": "cc -c -O2 -Wall -DTURBO=1 -I/home/dev/proj/include -mcpu=cortex-m4 -o f.o /home/dev/proj/src/f.c"}])
    run = analyse({"src/f.c": DB_SRC, "include/x.h": b"#define X 1\n", "build/compile_commands.json": db.encode()})
    got = [(f.function, f.ccn, f.configuration) for f in run.functions]
    assert got == [("f", 4, "build database")]               # TURBO active: 1 + 2 ifs + ?: = 4
    fr = run.file_results[0] if run.file_results[0].path == "src/f.c" else next(r for r in run.file_results if r.path == "src/f.c")
    assert "compile_commands.json" in fr.build_basis and "unknown" not in fr.build_basis
    assert any("ignored build flag -mcpu=cortex-m4" in w for w in fr.warnings)       # nothing is dropped silently


def test_compile_commands_without_the_define_gives_the_other_configuration():
    db = json.dumps([{"directory": "/x", "file": "/x/src/f.c", "arguments": ["cc", "-c", "src/f.c"]}])
    run = analyse({"src/f.c": DB_SRC, "compile_commands.json": db.encode()})
    assert [(f.function, f.ccn) for f in run.functions] == [("f", 2)]       # TURBO inactive: 1 + ?:


def test_user_flags_are_one_configuration_and_are_reported_as_such():
    run = analyse({"f.c": DB_SRC}, flags="-DTURBO -Wall -O2")
    assert [(f.ccn, f.configuration) for f in run.functions] == [(4, "user flags")]
    fr = run.file_results[0]
    assert "flags supplied by the user" in fr.build_basis and fr.status is AnalysisStatus.SUCCESS


def test_unknown_build_is_never_called_exact():
    run = analyse({"f.c": DB_SRC})
    fr = run.file_results[0]
    assert fr.status is AnalysisStatus.WARNING and "unknown build configuration" in fr.build_basis
    assert sorted(f.ccn for f in run.functions) == [2, 4]                   # default and -DTURBO=1: separate rows


# ------------------------------------------------------------------------------------------ include resolution
def test_include_paths_are_inferred_from_the_uploaded_tree():
    run = analyse({"drivers/uart.h": b"static inline int ready(int s) { return s & 1 ? 1 : 0; }\n",
                   "app/main.c": b'#include "drivers/uart.h"\nint poll(int s){ if (ready(s)) return 1; return 0; }\n'})
    got = {f.function: f.ccn for f in run.functions}
    assert got == {"ready": 2, "poll": 2}                                       # resolved although no -I was given
    assert all(not f.warnings for f in run.functions)


# ------------------------------------------------------------------------------------------ unreliable parses
def test_unresolved_types_never_produce_a_silently_wrong_number():
    # u32 is unknown (vendor header missing): Clang drops the loop from its tree. Truth: 1 + for + && + if = 4.
    src = b'#include "vendor_hal.h"\nint f(void) {\n    for (u32 i = 0; i < 10 && ready(); i++) {\n        if (i) break;\n    }\n    return 0;\n}\n'
    run = analyse({"f.c": src})
    f = run.functions[0]
    assert f.ccn is None and f.analysis_status is AnalysisStatus.WARNING          # withheld, not 1
    assert "withheld" in " ".join(f.warnings) and run.file_results[0].status is AnalysisStatus.PARTIAL
    assert any("vendor_hal.h" in w for w in run.file_results[0].warnings)


def test_undeclared_name_may_be_a_macro_so_the_value_is_withheld_with_a_lower_bound():
    # helper() is undeclared: it could be `#define helper(x) ((x) > 3 ? 1 : 0)` from a header we do not have.
    # The syntax tree gives 1 + if + && = 3, but that is only a LOWER bound -> withheld, never reported as exact.
    run = analyse({"f.c": b"int f(int a) {\n    if (a && helper(a)) return 1;\n    return 0;\n}\n"})
    f = run.functions[0]
    assert f.ccn is None and f.analysis_status is AnalysisStatus.WARNING
    assert "may be a macro" in " ".join(f.warnings) and "lower bound of 3" in " ".join(f.warnings)


def test_declared_helper_gives_the_exact_value_without_warning():
    run = analyse({"f.c": b"int helper(int);\nint f(int a) {\n    if (a && helper(a)) return 1;\n    return 0;\n}\n"}, flags="-UNOTHING")
    f = run.functions[0]
    assert f.ccn == 3 and not f.warnings


def test_type_errors_that_cannot_hide_a_macro_keep_the_value_with_a_warning():
    # no undeclared names: a plain type error. Every decision token is matched in the tree -> value kept, warned.
    run = analyse({"f.c": b"struct S { int a; };\nint f(struct S s) {\n    if (s.a && s.nope) return 1;\n    return 0;\n}\n"}, flags="-UNOTHING")
    f = run.functions[0]
    assert f.ccn == 3 and f.analysis_status is AnalysisStatus.WARNING


def test_vendor_keyword_without_definition_is_reported_and_a_define_fixes_it():
    src = b"__interrupt void isr(void) {\n    if (flag) { flag = 0; }\n}\nextern volatile int flag;\n"
    bad = analyse({"isr.c": src})
    assert bad.functions[0].analysis_status is AnalysisStatus.WARNING or bad.functions[0].ccn is None
    src2 = b"extern volatile int flag;\n__interrupt void isr(void) {\n    if (flag) { flag = 0; }\n}\n"
    good = analyse({"isr.c": src2}, flags="-D__interrupt=")
    assert [(f.function, f.ccn) for f in good.functions] == [("isr", 2)] and not good.functions[0].warnings


def test_malformed_source_is_not_reported_as_a_clean_success():
    run = analyse({"bad.c": b"int ok(int a) { return a ? 1 : 0; }\nint broken(int a) {\n    if (a) {\n        return 1;\n"})
    fr = run.file_results[0]
    assert fr.status in (AnalysisStatus.PARTIAL, AnalysisStatus.WARNING, AnalysisStatus.FAILED)
    by = {f.function: f for f in run.functions}
    assert by["ok"].ccn == 2
    if "broken" in by:
        assert by["broken"].ccn is None or by["broken"].analysis_status is AnalysisStatus.WARNING


def test_empty_and_comment_only_files_do_not_crash():
    run = analyse({"e.c": b"", "c.cpp": b"// nothing\n/* here */\n"})
    assert run.functions == []
    assert {r.path for r in run.file_results} | {k.path for k in run.skipped} >= {"e.c", "c.cpp"}   # accounted for


# ------------------------------------------------------------------------------------------ performance
def test_many_functions_and_files_are_analysed_quickly_and_completely():
    body = "".join(f"int fn{i}(int a, int b) {{ if (a > {i} && b) return 1; for (int k = 0; k < a; k++) b += k; return b; }}\n"
                   for i in range(1500))
    files = {f"big{n}.c": body.encode() for n in range(2)}
    files.update({f"s{n}.c": f"int s{n}(int a) {{ return a ? 1 : 0; }}\n".encode() for n in range(40)})
    start = time.perf_counter()
    run = analyse(files)
    elapsed = time.perf_counter() - start
    assert len(run.functions) == 3000 + 40 and all(f.ccn == 4 for f in run.functions if f.function.startswith("fn"))
    assert elapsed < 60, elapsed
