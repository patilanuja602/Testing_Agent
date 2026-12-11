"""Stage 4 tests: structured variable and type dependencies."""
from __future__ import annotations

import json
from pathlib import Path

from core.complexity import BuildSettings, ComplexityEngine
from core.complexity.build_config import load_compile_db
from models.analysis_result import (
    Language,
    MetadataAvailability,
    StagedFile,
    VariableScopeKind,
    VariableUsageKind,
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
    return {sf.display_path: engine.analyze_file(sf.disk_path, sf.display_path, sf.language) for sf in staged}


def test_variable_shadowing_globals_statics_members_usages_and_lambda_captures(tmp_path):
    code = """
int g_val = 10;
static int sg_val = 20;
struct Box { int m; };
void sink(int v) {}

void var_cases(int p, int &ref, int *ptr, int arr[4]) {
    static int sl_val = 1;
    int loc = p;
    {
        int loc = 99;
        loc += 1;
    }
    g_val = loc + sg_val + sl_val;
    *ptr = arr[0];
    int *ap = &loc;
    Box bx;
    bx.m = *ap;
    int mv = bx.m;
    (void)mv;
    if (loc > 0) {
        sink(loc);
    }
    auto lam = [loc, &ref](int a) {
        return loc + ref + a;
    };
    (void)lam(1);
}
"""
    res = _run_files(tmp_path, {"vars.cpp": (code, Language.CPP)})
    _fr, funcs = res["vars.cpp"]
    fn = next(f for f in funcs if f.function == "var_cases")
    lam = next(f for f in funcs if f.kind == "lambda")

    assert fn.variable_dependencies_availability is MetadataAvailability.AVAILABLE
    vdeps = fn.variable_dependencies

    # Shadowing: two distinct 'loc' declarations with distinct USRs
    locs = [v for v in vdeps if v.declaration.name == "loc"]
    assert len(locs) == 2
    assert locs[0].declaration.usr != locs[1].declaration.usr
    assert locs[0].declaration.scope is VariableScopeKind.LOCAL

    by_name = {v.declaration.name: v for v in vdeps if v.declaration.name != "loc"}
    assert by_name["p"].declaration.scope is VariableScopeKind.PARAMETER
    assert by_name["ref"].declaration.is_reference is True
    assert by_name["g_val"].declaration.scope is VariableScopeKind.GLOBAL
    assert by_name["sg_val"].declaration.scope is VariableScopeKind.STATIC_GLOBAL
    assert by_name["sl_val"].declaration.scope is VariableScopeKind.STATIC_LOCAL
    assert by_name["m"].declaration.scope is VariableScopeKind.MEMBER

    # Usage kinds
    assert VariableUsageKind.WRITE in {r.usage_kind for r in by_name["g_val"].references}
    assert VariableUsageKind.READ_WRITE in {r.usage_kind for r in locs[1].references}
    assert VariableUsageKind.DEREFERENCE in {r.usage_kind for r in by_name["ptr"].references}
    assert VariableUsageKind.ARRAY_INDEX in {r.usage_kind for r in by_name["arr"].references}
    assert VariableUsageKind.MEMBER_ACCESS in {r.usage_kind for r in by_name["m"].references}
    assert VariableUsageKind.ADDRESS_TAKEN in {r.usage_kind for r in locs[0].references}
    assert any(r.used_in_condition for r in locs[0].references)
    assert VariableUsageKind.CALL_ARGUMENT in {r.usage_kind for r in locs[0].references}
    assert VariableUsageKind.LAMBDA_CAPTURE in {r.usage_kind for r in locs[0].references}
    assert VariableUsageKind.LAMBDA_CAPTURE in {r.usage_kind for r in by_name["ref"].references}

    # Nested lambda has its own parameter 'a'
    lam_names = {v.declaration.name for v in lam.variable_dependencies}
    assert "a" in lam_names


def test_type_dependencies_typedefs_templates_incomplete_inheritance_and_macros(tmp_path):
    hdr = "struct HdrType { int h; };\n"
    code = """
#include "types.h"
#define DECL_VAR(T, N) T N = 0
typedef int MyInt;
typedef MyInt MyInt2;
struct Incomplete;
struct Base { int b; };
struct Derived : Base { int d; };
enum Color { RED };
union Data { int i; float f; };
template <typename T> struct Box { T v; };
template <> struct Box<double> { double v; };

MyInt2 type_cases(struct Incomplete *inc, int **pp, int (&fn_arr)[4]) {
    DECL_VAR(MyInt, mv);
    Derived drv;
    enum Color c = RED;
    union Data u;
    Box<int> bi;
    Box<double> bd;
    auto x = drv;
    decltype(x) y = x;
    HdrType ht;
    return mv + (int)c + u.i + bi.v + (int)bd.v + y.d + ht.h;
}
"""
    res = _run_files(tmp_path, {
        "types.h": (hdr, Language.CPP),
        "types.cpp": (code, Language.CPP),
    })
    _fr, funcs = res["types.cpp"]
    fn = next(f for f in funcs if f.function == "type_cases")
    assert fn.type_dependencies_availability is MetadataAvailability.AVAILABLE
    tdeps = fn.type_dependencies
    by_spell = {t.type_spelling: t for t in tdeps}

    # Typedef chain preserves alias + underlying + canonical
    t_my2 = by_spell["MyInt2"]
    assert t_my2.is_typedef is True
    assert t_my2.underlying_type == "MyInt"
    assert t_my2.canonical_type == "int"

    # Incomplete type
    t_inc = by_spell["struct Incomplete *"]
    assert t_inc.is_incomplete is True
    assert t_inc.pointer_depth == 1
    assert t_inc.availability is MetadataAvailability.PARTIAL

    # Pointer depth
    assert by_spell["int **"].pointer_depth == 2

    # Inheritance / base classes
    t_drv = by_spell["Derived"]
    assert t_drv.type_category == "record"
    assert any("Base" in bc for bc in t_drv.base_classes)

    # Enum & union
    assert by_spell["enum Color"].type_category == "enum"
    assert by_spell["union Data"].type_category == "union"

    # Templates & specializations
    t_bi = by_spell["Box<int>"]
    assert t_bi.type_category == "template_type" and t_bi.template_arguments == ["int"]
    t_bd = by_spell["Box<double>"]
    assert t_bd.template_arguments == ["double"]

    # decltype
    assert "decltype(x)" in by_spell
    assert by_spell["decltype(x)"].canonical_type == "Derived"

    # Header-defined type
    assert "HdrType" in by_spell
    assert by_spell["HdrType"].decl_name == "HdrType"


def test_configuration_preservation_for_variable_and_type_dependencies(tmp_path):
    src = tmp_path / "cfg_vt.c"
    src.write_text(
        "#ifdef USE_FLOAT\n"
        "typedef float val_t;\n"
        "static val_t g_alt = 1.0f;\n"
        "#else\n"
        "typedef int val_t;\n"
        "static val_t g_main = 1;\n"
        "#endif\n"
        "int compute(int x) {\n"
        "    val_t v = (val_t)x;\n"
        "#ifdef USE_FLOAT\n"
        "    return (int)(v + g_alt);\n"
        "#else\n"
        "    return (int)(v + g_main);\n"
        "#endif\n"
        "}\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "compile_commands.json"
    db_path.write_text(json.dumps([
        {"directory": str(tmp_path), "file": str(src), "command": f"cc -DUSE_FLOAT=1 -c {src}"},
        {"directory": str(tmp_path), "file": str(src), "command": f"cc -UUSE_FLOAT -c {src}"},
    ]), encoding="utf-8")
    sf = StagedFile("cfg_vt.c", src, Language.C, size=src.stat().st_size)
    db = load_compile_db(db_path, {str(src.resolve()): "cfg_vt.c"})
    engine = ComplexityEngine()
    engine.begin_project([sf], [sf], BuildSettings(compile_db=db))
    _fr, funcs = engine.analyze_file(src, "cfg_vt.c", Language.C)

    assert len(funcs) == 1
    fn = funcs[0]
    assert fn.ccn == 1
    assert len(fn.configuration_metadata) == 2

    var_sets = {
        cfg: {v.declaration.name for v in cm.variable_dependencies}
        for cfg, cm in fn.configuration_metadata.items()
    }
    type_canons = {
        cfg: {t.canonical_type for t in cm.type_dependencies if t.type_spelling == "val_t"}
        for cfg, cm in fn.configuration_metadata.items()
    }
    assert any("g_alt" in s and "g_main" not in s for s in var_sets.values())
    assert any("g_main" in s and "g_alt" not in s for s in var_sets.values())
    assert sorted(list(s) for s in type_canons.values()) == [["float"], ["int"]]
