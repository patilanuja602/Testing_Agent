"""Strict handling of missing information: header files, macro definitions, compiler flags, target configuration,
syntax-error recovery, foreign (GHS-style) toolchains.  The invariant tested everywhere: the application never shows a
value as sound when essential information is missing - it withholds the value or labels it (warning, basis, notes).

GHS notes: the construct spellings below are ILLUSTRATIVE GHS-style source.  No Green Hills compiler, manual or project was
available when these tests were written; nothing here proves compatibility with a GHS build (docs/EMBEDDED_COMPILERS.md)."""
import json

from models.analysis_result import AnalysisStatus, Language
from services.project_processor import run_source_analysis
from services.source_upload import UploadedItem, stage_uploads
from tests.helpers import SMALL_LIMITS, make_zip

BOTH = [Language.C, Language.CPP]


def analyse(entries, flags=""):
    project = stage_uploads([UploadedItem("p.zip", make_zip(entries))], SMALL_LIMITS)
    try:
        return run_source_analysis(project, project_name="P", selected_paths={f.display_path for f in project.files},
                                   selected_languages=BOTH, build_flags=flags)
    finally:
        project.cleanup()


def one(run):
    assert len(run.functions) == 1, [f.function for f in run.functions]
    return run.functions[0], run.file_results[0]


# ------------------------------------------------------------------------------------ missing headers
def test_missing_header_with_a_macro_used_like_a_function_withholds_the_value():
    # IS_SET would come from cfg.h; if it is `((x) & 1 ? 1 : 0)` the true CCN is 3, the syntax tree sees 2.
    f, fr = one(analyse({"f.c": b'#include "cfg.h"\nint f(int x) {\n    if (IS_SET(x)) return 1;\n    return 0;\n}\n'}))
    assert f.ccn is None and "may be a macro" in " ".join(f.warnings)
    assert fr.status is AnalysisStatus.PARTIAL and any("cfg.h" in w for w in fr.warnings)


def test_missing_header_without_any_unknown_name_still_marks_every_function_unverified():
    f, fr = one(analyse({"g.c": b'#include "missing.h"\nint g(int a) {\n    if (a > 1) return 1;\n    return 0;\n}\n'}))
    assert f.ccn == 2                                                      # nothing suggests it is wrong ...
    assert f.analysis_status is AnalysisStatus.WARNING                     # ... but it is never presented as verified
    assert any("not found and treated as empty" in w and "missing.h" in w for w in f.warnings)
    assert fr.status is AnalysisStatus.WARNING and any("missing.h" in w for w in fr.warnings)


def test_a_stub_header_cannot_turn_a_missing_object_like_macro_into_a_silent_value():
    f, _ = one(analyse({"h.c": b'#include "limits_cfg.h"\nint h(int n) {\n    if (n > MAX_ITEMS) return 1;\n    return 0;\n}\n'}))
    assert f.ccn is None and f.analysis_status is AnalysisStatus.WARNING


# ------------------------------------------------------------------------------------ missing macro definitions
COND = b"int f(int x) {\n#if FEATURE_X\n    if (x > 1) return 1;\n#endif\n    return 0;\n}\n"


def test_macro_tested_by_if_but_defined_nowhere_is_reported_on_file_and_function():
    run = analyse({"f.c": COND}, flags="-DOTHER=1")                          # a known (user) configuration, FEATURE_X unknown
    f, fr = one(run)
    assert f.ccn == 1 and f.analysis_status is AnalysisStatus.WARNING
    assert any("FEATURE_X" in w and "defined nowhere" in w for w in fr.warnings)
    assert any("depends on macro(s) FEATURE_X" in w for w in f.warnings)


def test_defining_or_explicitly_undefining_the_macro_removes_the_warning_and_changes_the_value_when_it_matters():
    on, _ = one(analyse({"f.c": COND}, flags="-DFEATURE_X=1"))
    off, fr = one(analyse({"f.c": COND}, flags="-UFEATURE_X"))
    assert (on.ccn, on.warnings) == (2, []) and (off.ccn, off.warnings) == (1, []) and fr.status is AnalysisStatus.SUCCESS


# ------------------------------------------------------------------------------------ flags unavailable
def test_no_build_information_is_never_presented_as_build_specific():
    run = analyse({"f.c": b"int f(int a) { return a ? 1 : 0; }\n"})
    f, fr = one(run)
    assert "unknown build configuration" in fr.build_basis and "not build-specific" in fr.build_basis
    assert f.configuration == "default (no -D)"


# ------------------------------------------------------------------------------------ target / compiler context
def db_entry(compiler, flags):
    return json.dumps([{"directory": "/w", "file": "/w/f.c", "command": f"{compiler} -c {flags} f.c"}]).encode()


TARGET_SRC = (b"#ifdef __arm__\nint a(int x) { if (x) { return 1; } if (x > 5) { return 2; } return 0; }\n#else\n"
              b"int a(int x) { return x ? 1 : 0; }\n#endif\n")


def test_ghs_style_compile_database_is_applied_but_never_called_build_specific():
    db = db_entry("/opt/ghs/ccarm", "-cpu=cortex_r5 -DCONFIG_A=1 -object_dir=obj")
    run = analyse({"f.c": b"int a(int x) { return x ? 1 : 0; }\n", "compile_commands.json": db})
    f, fr = one(run)
    assert f.ccn == 2 and f.analysis_status is AnalysisStatus.WARNING
    assert any("not host gcc/clang" in w and "ccarm" in w for w in f.warnings)
    assert any("-cpu=cortex_r5' is not translated" in w for w in f.warnings)
    assert any("Toolchain/target NOT reproduced" in w for w in fr.warnings) and fr.status is AnalysisStatus.WARNING
    assert any("ignored build flag" in w for w in fr.warnings)                  # untranslated flags are listed
    assert "Clang on the host target" in fr.build_basis


def test_host_gcc_compile_database_without_target_flags_has_no_toolchain_warning_but_says_clang_is_used():
    run = analyse({"f.c": b"int a(int x) { return x ? 1 : 0; }\n", "compile_commands.json": db_entry("gcc", "-O2 -DX=1")})
    f, fr = one(run)
    assert not f.warnings and fr.status is AnalysisStatus.SUCCESS and "Clang" in fr.build_basis


def test_target_macros_that_the_analysis_context_does_not_define_are_reported_not_silently_assumed_off():
    # `__arm__` is not defined by Clang on the host: the #else branch is analysed (CCN 2) - the code of an ARM build has CCN 3.
    f, fr = one(analyse({"f.c": TARGET_SRC}, flags="-DOTHER=1"))
    assert f.ccn == 2
    assert any("compiler/target macro(s) __arm__" in w for w in fr.warnings)
    assert any("depends on macro(s) __arm__" in w for w in f.warnings)


def test_a_target_chosen_by_the_user_changes_the_result_and_is_labelled_as_clangs_model_of_the_target():
    f, fr = one(analyse({"f.c": TARGET_SRC}, flags="--target=arm-none-eabi"))
    assert f.ccn == 3                                           # Clang's ARM model defines __arm__
    assert any("Clang's model of that target" in w for w in f.warnings)
    assert fr.status is AnalysisStatus.WARNING


def test_supplying_the_compilers_own_predefined_macro_selects_the_intended_branch():
    f, fr = one(analyse({"f.c": TARGET_SRC}, flags="-D__arm__=1"))
    assert f.ccn == 3 and not [w for w in fr.warnings if "__arm__" in w]


# ------------------------------------------------------------------------------------ syntax recovery / vendor syntax
def test_errors_outside_function_bodies_are_reported_on_the_file():
    run = analyse({"f.c": b"int broken_global = ;\nint ok(int a) { return a ? 1 : 0; }\n"}, flags="-DOTHER=1")
    fr = run.file_results[0]
    assert any("compiler error(s) outside function bodies" in w for w in fr.warnings) and fr.status is not AnalysisStatus.SUCCESS


GHS_STYLE = (b"#pragma ghs section text=\".fast\"\n__packed struct Frame { unsigned char a; unsigned char b; };\n"
             b"__interrupt void isr(void) {\n    if (flag) { flag = 0; }\n}\nextern volatile int flag;\n")


def test_ghs_style_vendor_keywords_are_never_counted_silently_and_a_define_resolves_them():
    # (illustrative GHS-style spellings; not validated against a GHS compiler)
    bad = analyse({"isr.c": GHS_STYLE}, flags="-DOTHER=1")
    assert all(f.ccn is None or f.analysis_status is AnalysisStatus.WARNING for f in bad.functions)
    src = b"#pragma ghs section text=\".fast\"\nextern volatile int flag;\n__interrupt void isr(void) {\n    if (flag) { flag = 0; }\n}\n"
    good = analyse({"isr.c": src}, flags="-D__interrupt= -D__packed=")
    f, fr = one(good)
    assert f.ccn == 2 and not f.warnings                      # unknown `#pragma ghs ...` is ignored by Clang; keywords defined away
