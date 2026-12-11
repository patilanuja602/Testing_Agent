"""Stage 3 tests: structured AST branch/condition facts and function call dependencies."""
from __future__ import annotations

import json
from pathlib import Path

from core.complexity import BuildSettings, ComplexityEngine
from core.complexity.build_config import load_compile_db
from models.analysis_result import (
    CallResolutionKind,
    Language,
    MetadataAvailability,
    StagedFile,
)


def _analyse(tmp_path: Path, filename: str, code: str, language: Language, flags=None, explore: bool = False):
    p = tmp_path / filename
    p.write_text(code, encoding="utf-8")
    sf = StagedFile(filename, p, language, size=p.stat().st_size)
    engine = ComplexityEngine()
    engine.begin_project([sf], [sf], BuildSettings(user_flags=list(flags or []), explore_configurations=explore))
    return engine.analyze_file(p, filename, language)


def test_branch_facts_c_control_flow_and_do_while_zero(tmp_path):
    code = """
#define CHECK_MACRO(v) if ((v) > 10) { (v) = 10; }
int c_branches(int a, int b) {
    if (a > 0 && b > 0) {
        if (a > 10) {
            a = 10;
        }
    } else if (b < 0) {
        b = 0;
    } else {
        a = 1;
    }
    for (int i = 0; i < a; i++) {
        b += i;
    }
    while (a > 0) {
        a--;
    }
    do {
        a++;
    } while (a < 3);
    do {
        b++;
    } while (0);
    switch (b) {
        case 1: b = 2; break;
        default: b = 0; break;
    }
    CHECK_MACRO(a);
    return (a > b) ? a : b;
}
"""
    fr, funcs = _analyse(tmp_path, "branches.c", code, Language.C)
    assert len(funcs) == 1
    fn = funcs[0]
    assert fn.branch_facts_availability is MetadataAvailability.AVAILABLE
    kinds = [f.construct_kind for f in fn.branch_facts]

    for expected in ("if", "logical_and", "else_if", "else", "for", "while", "do_while", "switch", "case", "default", "ternary"):
        assert expected in kinds

    # Nested if has parent_fact_id pointing to outer if
    ifs = [f for f in fn.branch_facts if f.construct_kind == "if"]
    assert any(f.parent_fact_id is not None for f in ifs)
    # Condition text extracted accurately
    outer_if = ifs[0]
    assert outer_if.condition is not None and "a > 0 && b > 0" in (outer_if.condition.text or "")
    assert outer_if.function_id == fn.function_id
    assert outer_if.configuration == fn.configuration

    # do {} while (0) is excluded from CCN while normal do-while counts
    do_facts = [f for f in fn.branch_facts if f.construct_kind == "do_while"]
    assert len(do_facts) == 2
    assert do_facts[0].counts_as_ccn_decision is True and do_facts[0].excluded_from_ccn is False
    assert do_facts[1].counts_as_ccn_decision is False and do_facts[1].excluded_from_ccn is True

    # Macro-generated branch has macro-expanded condition availability handled safely
    macro_if = ifs[-1]
    assert macro_if.condition is not None
    assert macro_if.condition.is_macro_expanded is True or macro_if.source_range.availability is MetadataAvailability.UNAVAILABLE


def test_branch_facts_cpp_constexpr_range_for_catch_alt_tokens_and_lambda_ownership(tmp_path):
    code = """
int cpp_branches(int x, int y) {
    if constexpr (sizeof(int) >= 4) {
        x += 1;
    }
    int arr[3] = {1, 2, 3};
    for (int v : arr) {
        x += v;
    }
    try {
        if (x > 0 and (y > 0 or x == 5)) {
            x--;
        }
    } catch (int e) {
        x = e;
    }
    auto lam = [](int k) {
        if (k > 0) {
            return k;
        }
        return 0;
    };
    return lam(x);
}
"""
    _fr, funcs = _analyse(tmp_path, "cpp_branches.cpp", code, Language.CPP)
    by_kind = {f.kind: f for f in funcs}
    outer = by_kind["function"]
    lam = by_kind["lambda"]

    outer_kinds = [b.construct_kind for b in outer.branch_facts]
    assert "if_constexpr" in outer_kinds
    assert "range_for" in outer_kinds
    assert "catch" in outer_kinds
    assert "logical_and" in outer_kinds
    assert "logical_or" in outer_kinds

    alt_tokens = [b.associated_info for b in outer.branch_facts if b.construct_kind in ("logical_and", "logical_or")]
    assert "alternative_token:and" in alt_tokens
    assert "alternative_token:or" in alt_tokens

    # Lambda owns its own 'if' branch, not attributed to outer function
    assert len(lam.branch_facts) == 1
    assert lam.branch_facts[0].construct_kind == "if"
    assert lam.branch_facts[0].function_id == lam.function_id
    # Outer function only has 2 'if'/'if_constexpr' (not 3)
    assert sum(1 for b in outer.branch_facts if b.construct_kind in ("if", "if_constexpr")) == 2


def test_c_and_cpp_function_call_classifications_and_lambda_ownership(tmp_path):
    code = """
#include <stddef.h>
void *malloc(size_t);
void free(void *);

struct Base {
    virtual void vmethod(int x) {}
};
struct Widget {
    Widget(int a) {}
    void helper(int x) {}
    int operator+(int b) const { return b; }
};
int c_helper(int v) { return v + 1; }
template <typename T>
T id_tmpl(T x) { return x; }

int caller(Base *b, Base &br, Widget w, int (*fp)(int)) {
    int r = c_helper(1);
    w.helper(r);
    Widget w2(10);
    int z = w + 5;
    b->vmethod(1);
    br.vmethod(2);
    r = fp(r);
    r = id_tmpl(r);
    void *p = malloc(16);
    free(p);
    auto lam = [&]() {
        return c_helper(99);
    };
    return lam() + z;
}
"""
    _fr, funcs = _analyse(tmp_path, "calls.cpp", code, Language.CPP)
    caller = next(f for f in funcs if f.function == "caller")
    lam = next(f for f in funcs if f.kind == "lambda")

    assert caller.call_dependencies_availability is MetadataAvailability.AVAILABLE
    calls = caller.call_dependencies
    names = [c.target.callee_name for c in calls]
    assert "c_helper" in names
    assert "helper" in names
    assert "Widget" in names
    assert "operator+" in names
    assert "vmethod" in names
    assert "fp" in names
    assert "id_tmpl" in names
    assert "malloc" in names
    assert "free" in names
    assert "operator()" in names

    # Check classifications
    by_name = {}
    for c in calls:
        by_name.setdefault(c.target.callee_name, []).append(c)

    assert by_name["c_helper"][0].classification is CallResolutionKind.DIRECT
    assert by_name["c_helper"][0].target.callee_usr
    assert by_name["helper"][0].target.is_member_call is True
    assert by_name["Widget"][0].target.is_constructor_call is True
    assert by_name["operator+"][0].target.is_operator_call is True
    # Virtual dispatch possible (never falsely claimed as known runtime target)
    assert all(c.classification is CallResolutionKind.VIRTUAL_DISPATCH_POSSIBLE for c in by_name["vmethod"])
    assert all(c.target.is_virtual_dispatch_possible for c in by_name["vmethod"])
    # Function pointer -> indirect
    assert by_name["fp"][0].classification is CallResolutionKind.INDIRECT
    assert by_name["fp"][0].resolution_status is MetadataAvailability.PARTIAL
    # Lambda call inside lambda belongs to lambda, not caller (caller only has 1 c_helper call)
    assert len(by_name["c_helper"]) == 1
    assert any(c.target.callee_name == "c_helper" for c in lam.call_dependencies)
    assert all(c.caller_function_id == lam.function_id for c in lam.call_dependencies)


def test_unresolved_call_and_header_defined_function_calls(tmp_path):
    hdr = tmp_path / "hdr.h"
    hdr.write_text("static inline int hdr_fn(int a) { return a > 0 ? a : 0; }\n", encoding="utf-8")
    src = tmp_path / "main.c"
    src.write_text(
        '#include "hdr.h"\n'
        "int main_fn(int x) {\n"
        "    int y = hdr_fn(x);\n"
        "    return missing_fn(y);\n"
        "}\n",
        encoding="utf-8",
    )
    st = [
        StagedFile("hdr.h", hdr, Language.C, size=hdr.stat().st_size),
        StagedFile("main.c", src, Language.C, size=src.stat().st_size),
    ]
    engine = ComplexityEngine()
    engine.begin_project(st, st, BuildSettings(explore_configurations=False))
    _fr, funcs = engine.analyze_file(src, "main.c", Language.C)
    main_fn = funcs[0]
    unresolved = [c for c in main_fn.call_dependencies if c.classification is CallResolutionKind.UNRESOLVED]
    assert len(unresolved) == 1
    assert unresolved[0].target.callee_name == "missing_fn"
    assert unresolved[0].resolution_status is MetadataAvailability.UNAVAILABLE


def test_configuration_preservation_for_identical_ccn_different_branches_and_calls(tmp_path):
    src = tmp_path / "comm.c"
    src.write_text(
        "void send_uart(void);\n"
        "void send_spi(void);\n"
        "void dispatch(int ready) {\n"
        "    if (ready) {\n"
        "#ifdef USE_UART\n"
        "        send_uart();\n"
        "#else\n"
        "        send_spi();\n"
        "#endif\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "compile_commands.json"
    db_path.write_text(json.dumps([
        {"directory": str(tmp_path), "file": str(src), "command": f"cc -DUSE_UART=1 -c {src}"},
        {"directory": str(tmp_path), "file": str(src), "command": f"cc -UUSE_UART -c {src}"},
    ]), encoding="utf-8")
    sf = StagedFile("comm.c", src, Language.C, size=src.stat().st_size)
    db = load_compile_db(db_path, {str(src.resolve()): "comm.c"})
    engine = ComplexityEngine()
    engine.begin_project([sf], [sf], BuildSettings(compile_db=db))
    _fr, funcs = engine.analyze_file(src, "comm.c", Language.C)

    assert len(funcs) == 1
    fn = funcs[0]
    assert fn.ccn == 2
    assert len(fn.configuration_metadata) == 2

    callees_per_cfg = {
        cfg_label: [c.target.callee_name for c in cm.call_dependencies]
        for cfg_label, cm in fn.configuration_metadata.items()
    }
    assert sorted(callees_per_cfg.values()) == [["send_spi"], ["send_uart"]]
