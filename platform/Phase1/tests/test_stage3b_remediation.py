"""Stage 3B regression tests: macro provenance (B-3, B-2), GNU case ranges (B-1),
allocation expressions (C-1), and orthogonal call dimensions (C-2)."""
from __future__ import annotations

from pathlib import Path

from core.complexity import BuildSettings, ComplexityEngine
from models.analysis_result import (
    CallDispatchKind,
    CallOperationKind,
    CallResolutionKind,
    CallResolutionStatus,
    CallTargetScope,
    CcnContributionStatus,
    DefinitionPresence,
    Language,
    MetadataAvailability,
    SourceOriginKind,
    StagedFile,
)


def _run_files(tmp_path: Path, files: dict[str, tuple[str, Language]], flags=None):
    staged = []
    for name, (code, lang) in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(code, encoding="utf-8")
        staged.append(StagedFile(name, p, lang, size=p.stat().st_size))
    engine = ComplexityEngine()
    engine.begin_project(staged, staged, BuildSettings(user_flags=list(flags or []), explore_configurations=False))
    out = {}
    for sf in staged:
        out[sf.display_path] = engine.analyze_file(sf.disk_path, sf.display_path, sf.language)
    return out


def test_b3_system_macro_assert_and_project_macro_provenance(tmp_path):
    code = """
#include <assert.h>
#define INNER_CHK(v) if ((v) > 5) { (v) = 5; }
#define OUTER_CHK(v) INNER_CHK(v)
#define IF_COND(c, x) if (c) { (x)++; }
#define LOOP_N(n) for (int i = 0; i < (n); i++)

int macro_test(int a, int b) {
    assert(a > 0 && b > 0);
    if (a > 0) {
        a--;
    }
    OUTER_CHK(a);
    IF_COND(a > 1 && b > 1, a);
    LOOP_N(3) {
        b++;
    }
    return a + b;
}
"""
    res = _run_files(tmp_path, {"m.c": (code, Language.C)})
    _fr, funcs = res["m.c"]
    fn = funcs[0]
    # assert() excluded, normal if (+1), OUTER_CHK if (+1), IF_COND if (+1) + && (+1), LOOP_N for (+1) => CCN = 6
    assert fn.ccn == 6

    sys_facts = [b for b in fn.branch_facts if b.origin is SourceOriginKind.SYSTEM_HEADER_MACRO]
    assert len(sys_facts) >= 1
    for sf in sys_facts:
        assert sf.ccn_status is CcnContributionStatus.EXCLUDED_BY_EXISTING_CONVENTION
        assert sf.counts_as_ccn_decision is False
        assert sf.excluded_from_ccn is True

    main_ifs = [b for b in fn.branch_facts if b.origin is SourceOriginKind.MAIN_SOURCE and b.construct_kind == "if"]
    assert len(main_ifs) == 1
    assert main_ifs[0].ccn_status is CcnContributionStatus.COUNTED
    assert main_ifs[0].counts_as_ccn_decision is True
    assert main_ifs[0].condition is not None and main_ifs[0].condition.text == "a > 0"

    proj_macros = [b for b in fn.branch_facts if b.origin is SourceOriginKind.PROJECT_MACRO]
    assert len(proj_macros) >= 3
    for pm in proj_macros:
        assert pm.macro_provenance is not None and pm.macro_provenance.is_macro_expanded is True
        assert pm.macro_provenance.expansion_range is not None
        assert pm.macro_provenance.spelling_range is not None


def test_b2_macro_internal_if_and_argument_distinction(tmp_path):
    code = """
#define SAFE_DO(s) do { if (s) { (s)++; } } while (0)
#define DUAL(c, body_flag) if ((c) && (body_flag)) { (body_flag) = 0; }
#define LIT_IF(x) if (1) { (x)++; }

void macro_if_cases(int a, int b) {
    SAFE_DO(a);
    DUAL(a > 0 || b > 0, b);
    LIT_IF(a);
}
"""
    res = _run_files(tmp_path, {"m2.c": (code, Language.C)})
    _fr, funcs = res["m2.c"]
    fn = funcs[0]
    ifs = [b for b in fn.branch_facts if b.construct_kind == "if"]
    assert len(ifs) == 3
    for b in ifs:
        assert b.macro_provenance is not None
        assert b.macro_provenance.is_macro_expanded is True
        assert b.origin is SourceOriginKind.PROJECT_MACRO
        # Never silently empty string
        if b.condition and b.condition.text is not None:
            assert b.condition.text != ""


def test_b1_gnu_case_ranges_and_switch_variants(tmp_path):
    code = """
enum Mode { M_A = 10, M_B = 20 };
int case_ranges(int x, char ch, enum Mode m) {
    int out = 0;
    switch (x) {}
    switch (x) {
        case 3 ... 5:
            out += 1;
            break;
        case -5 ... -1:
            out += 2;
        case 10:
        case 11:
            out += 3;
            break;
        default:
            switch (ch) {
                case 'a' ... 'z':
                    out += 4;
                    break;
                default:
                    break;
            }
    }
    switch (m) {
        case M_A ... M_B:
            out += 5;
            break;
        default:
            break;
    }
    return out;
}
"""
    res = _run_files(tmp_path, {"sw.c": (code, Language.C)})
    _fr, funcs = res["sw.c"]
    fn = funcs[0]
    cases = [b for b in fn.branch_facts if b.construct_kind == "case"]
    ranged = [c for c in cases if c.case_range is not None and c.case_range.is_range]
    assert len(ranged) == 4
    assert ranged[0].case_range.lower_value == 3 and ranged[0].case_range.upper_value == 5
    assert ranged[0].case_range.ellipsis_range is not None
    assert ranged[1].case_range.lower_value == -5 and ranged[1].case_range.upper_value == -1
    assert ranged[2].case_range.lower_value == ord("a") and ranged[2].case_range.upper_value == ord("z")
    assert ranged[3].case_range.lower_value == 10 and ranged[3].case_range.upper_value == 20


def test_c1_allocation_and_deallocation_expressions(tmp_path):
    code = """
#include <stddef.h>
void *operator new(size_t, void *p) noexcept { return p; }
struct Obj {
    Obj(int v) {}
    void *operator new(size_t sz) { return nullptr; }
    void operator delete(void *p) {}
};
void alloc_test(void *buf) {
    int *p = new int(5);
    delete p;
    int *arr = new int[4];
    delete[] arr;
    Obj *o = new Obj(1);
    delete o;
    int *pl = new (buf) int(2);
    (void)pl;
}
"""
    res = _run_files(tmp_path, {"alloc.cpp": (code, Language.CPP)})
    _fr, funcs = res["alloc.cpp"]
    fn = next(f for f in funcs if f.function == "alloc_test")
    allocs = [c for c in fn.call_dependencies if c.operation_kind is CallOperationKind.ALLOCATION_EXPRESSION]
    deallocs = [c for c in fn.call_dependencies if c.operation_kind is CallOperationKind.DEALLOCATION_EXPRESSION]
    assert len(allocs) == 4
    assert len(deallocs) == 3

    # None of new/delete are falsely marked UNRESOLVED
    for c in allocs + deallocs:
        assert c.classification is not CallResolutionKind.UNRESOLVED
        assert c.call_resolution_status is CallResolutionStatus.RESOLVED
        assert c.allocation_info is not None

    # Array flags
    assert allocs[1].allocation_info.is_array is True
    assert deallocs[1].allocation_info.is_array is True
    # Associated constructor on new Obj(1) without duplicate CONSTRUCTOR_CALL
    assert allocs[2].allocation_info.associated_constructor_name == "Obj::Obj"
    assert not [c for c in fn.call_dependencies if c.operation_kind is CallOperationKind.CONSTRUCTOR_CALL]
    # Placement new
    assert allocs[3].allocation_info.is_placement is True


def test_c2_orthogonal_call_dimensions_and_definition_presence(tmp_path):
    hdr = """
void defined_in_other(void);
void decl_only_missing(void);
"""
    other = """
#include "api.h"
void defined_in_other(void) {}
"""
    main = """
#include <stdlib.h>
#include "api.h"
static void local_fn(void) {}
void run_calls(void (*fp)(void)) {
    local_fn();
    defined_in_other();
    decl_only_missing();
    free(0);
    fp();
}
"""
    res = _run_files(tmp_path, {
        "api.h": (hdr, Language.C),
        "other.c": (other, Language.C),
        "main.c": (main, Language.C),
    })
    _fr, funcs = res["main.c"]
    fn = next(f for f in funcs if f.function == "run_calls")
    by_name = {c.target.callee_name: c for c in fn.call_dependencies}

    c_loc = by_name["local_fn"]
    assert c_loc.dispatch_kind is CallDispatchKind.DIRECT
    assert c_loc.target_scope is CallTargetScope.PROJECT
    assert c_loc.definition_presence is DefinitionPresence.DEFINITION_IN_TRANSLATION_UNIT
    assert c_loc.classification is CallResolutionKind.DIRECT

    c_oth = by_name["defined_in_other"]
    assert c_oth.dispatch_kind is CallDispatchKind.DIRECT
    assert c_oth.target_scope is CallTargetScope.PROJECT
    assert c_oth.definition_presence is DefinitionPresence.NOT_FOUND_IN_ANALYZED_INPUTS  # in single-TU C, other.c is separate TU

    c_miss = by_name["decl_only_missing"]
    assert c_miss.dispatch_kind is CallDispatchKind.DIRECT
    assert c_miss.target_scope is CallTargetScope.PROJECT
    assert c_miss.definition_presence is DefinitionPresence.NOT_FOUND_IN_ANALYZED_INPUTS
    assert c_miss.classification is CallResolutionKind.EXTERNAL

    c_sys = by_name["free"]
    assert c_sys.target_scope is CallTargetScope.SYSTEM
    assert c_sys.definition_presence is DefinitionPresence.DECLARATION_ONLY_OUTSIDE_ANALYZED_INPUTS
    assert c_sys.classification is CallResolutionKind.EXTERNAL

    c_fp = by_name["fp"]
    assert c_fp.dispatch_kind is CallDispatchKind.INDIRECT
    assert c_fp.call_resolution_status is CallResolutionStatus.PARTIAL
    assert c_fp.classification is CallResolutionKind.INDIRECT
