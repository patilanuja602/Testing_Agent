"""Stage 2 tests: structured parameters, return types, Clang USR, source provenance, and compatibility."""
from __future__ import annotations

import hashlib
from pathlib import Path

import clang.cindex as ci

from core.complexity import BuildSettings, ComplexityEngine
from core.complexity.metadata_collector import collect_function_metadata
from core.result_normalizer import flag_duplicates, results_to_dataframe
from models.analysis_result import (
    AnalysisStatus,
    FunctionResult,
    Language,
    MetadataAvailability,
    StagedFile,
)
from services.report_generator import build_csv, build_workbook


def _run_code(tmp_path: Path, filename: str, code: str, language: Language, flags=None):
    p = tmp_path / filename
    p.write_bytes(code.encode("utf-8"))
    sf = StagedFile(filename, p, language, size=p.stat().st_size)
    engine = ComplexityEngine()
    engine.begin_project([sf], [sf], BuildSettings(user_flags=list(flags or []), explore_configurations=False))
    return engine.analyze_file(p, filename, language), p


def test_c_parameters_named_unnamed_pointer_restrict_array_fnptr_typedef(tmp_path):
    code = """
typedef unsigned int u32;
int c_params(
    int named,
    int,
    const int *p_const_data,
    int * const p_const_ptr,
    const int * restrict p_restrict,
    int arr[4],
    int (*fp)(double, const char *),
    u32 count
) {
    return named + (int)count;
}
"""
    (fr, funcs), path = _run_code(tmp_path, "params.c", code, Language.C)
    assert fr.status is AnalysisStatus.SUCCESS
    assert len(funcs) == 1
    fn = funcs[0]
    assert fn.parameters == 8
    assert fn.parameters_availability is MetadataAvailability.AVAILABLE
    ps = fn.parameters_info
    assert [p.index for p in ps] == list(range(8))

    assert ps[0].name == "named" and ps[0].type_spelling == "int" and ps[0].type_category == "builtin"
    assert ps[1].name == "" and ps[1].type_spelling == "int"
    assert ps[2].is_pointer and not ps[2].is_const and ps[2].pointee_const
    assert ps[3].is_pointer and ps[3].is_const and not ps[3].pointee_const
    assert ps[4].is_pointer and ps[4].is_restrict and ps[4].pointee_const
    assert ps[5].is_array and ps[5].type_category == "array"
    assert ps[6].is_function_pointer and ps[6].is_pointer and ps[6].type_category == "function_pointer"
    assert ps[7].type_spelling == "u32" and ps[7].canonical_type == "unsigned int" and ps[7].type_category == "typedef"
    for p in ps:
        assert p.source_range is not None
        assert p.source_range.availability is MetadataAvailability.AVAILABLE
        assert p.source_range.file == "params.c"


def test_cpp_parameters_refs_templates_and_default_arguments(tmp_path):
    code = """
typedef int MyInt;
int cpp_refs(int &lv, int &&rv, MyInt def_val = 42, const char *msg = "ok") {
    return lv + rv + def_val + (msg ? 1 : 0);
}

template <typename T>
T tmpl_fn(T a, const T &b) {
    return a + b;
}
"""
    (_fr, funcs), _ = _run_code(tmp_path, "cpp_params.cpp", code, Language.CPP)
    by_name = {f.function: f for f in funcs}

    f_refs = by_name["cpp_refs"]
    ps = f_refs.parameters_info
    assert len(ps) == 4
    assert ps[0].is_lvalue_reference and not ps[0].is_rvalue_reference
    assert ps[1].is_rvalue_reference and not ps[1].is_lvalue_reference
    assert ps[2].has_default_argument and ps[2].default_argument == "42"
    assert ps[2].type_spelling == "MyInt" and ps[2].canonical_type == "int"
    assert ps[3].has_default_argument and ps[3].default_argument == '"ok"'

    f_tmpl = by_name["tmpl_fn"]
    tps = f_tmpl.parameters_info
    assert len(tps) == 2
    assert tps[0].name == "a" and tps[0].type_spelling == "T"
    assert tps[1].name == "b" and tps[1].is_lvalue_reference


def test_return_types_and_ctor_dtor_not_applicable(tmp_path):
    code = """
enum Color { RED, GREEN };
struct Box {
    int v;
    Box(int x) : v(x) {}
    ~Box() {}
    void reset() { v = 0; }
    int get_int() const { return v; }
    double get_double() const { return (double)v; }
    const char *get_ptr() const { return "x"; }
    int &get_ref() { return v; }
    Box make_copy() const { return *this; }
    enum Color get_color() const { return RED; }
};
"""
    (_fr, funcs), _ = _run_code(tmp_path, "ret.cpp", code, Language.CPP)
    by_sig = {f.signature: f for f in funcs}

    assert by_sig["Box::Box(int)"].return_type_info.availability is MetadataAvailability.NOT_APPLICABLE
    assert by_sig["Box::~Box()"].return_type_info.availability is MetadataAvailability.NOT_APPLICABLE

    r_void = by_sig["Box::reset()"].return_type_info
    assert r_void.availability is MetadataAvailability.AVAILABLE and r_void.type_category == "void"

    r_int = by_sig["Box::get_int() const"].return_type_info
    assert r_int.type_spelling == "int" and r_int.type_category == "builtin"

    r_dbl = by_sig["Box::get_double() const"].return_type_info
    assert r_dbl.type_spelling == "double" and r_dbl.type_category == "builtin"

    r_ptr = by_sig["Box::get_ptr() const"].return_type_info
    assert r_ptr.is_pointer and r_ptr.pointee_const and r_ptr.type_category == "pointer"

    r_ref = by_sig["Box::get_ref()"].return_type_info
    assert r_ref.is_lvalue_reference and r_ref.type_category == "lvalue_reference"

    r_box = by_sig["Box::make_copy() const"].return_type_info
    assert r_box.type_category == "record" and "Box" in (r_box.type_spelling or "")

    r_enum = by_sig["Box::get_color() const"].return_type_info
    assert r_enum.type_category == "enum"


def test_usr_overloads_utf8_offsets_exact_body_and_sha256(tmp_path):
    code = (
        "// UTF-8 prefix: café αβγ 🚀\n"
        "int add(int a, int b) {\n"
        "    return a + b;\n"
        "}\n"
        "double add(double a, double b) {\n"
        "    return a + b;\n"
        "}\n"
    )
    (fr, funcs), path = _run_code(tmp_path, "utf8.cpp", code, Language.CPP)
    raw_bytes = path.read_bytes()
    expected_sha = hashlib.sha256(raw_bytes).hexdigest()

    assert fr.source_sha256 == expected_sha
    assert len(funcs) == 2
    f_int, f_dbl = funcs[0], funcs[1]

    # Overloads have distinct USRs and separate from function_id
    assert f_int.usr and f_dbl.usr and f_int.usr != f_dbl.usr
    assert f_int.usr != f_int.function_id
    assert f_int.usr_availability is MetadataAvailability.AVAILABLE

    for fn in funcs:
        sm = fn.source_metadata
        assert sm is not None
        assert sm.file_sha256 == expected_sha
        assert sm.sha256_availability is MetadataAvailability.AVAILABLE
        assert sm.has_body is True
        assert sm.body_availability is MetadataAvailability.AVAILABLE
        assert sm.declaration_range is not None
        assert sm.body_range is not None
        dr, br = sm.declaration_range, sm.body_range
        assert dr.file == "utf8.cpp" and br.file == "utf8.cpp"
        assert dr.start_offset is not None and dr.end_offset is not None
        assert br.start_offset is not None and br.end_offset is not None
        assert dr.start_offset < br.start_offset < br.end_offset <= dr.end_offset
        # UTF-8 byte offsets slice the exact original body including braces
        assert raw_bytes[br.start_offset:br.end_offset].decode("utf-8") == sm.source_body
        assert sm.source_body.startswith("{") and sm.source_body.endswith("}")


def test_declaration_without_body_and_macro_expanded_body(tmp_path):
    # 1. Declaration without body via direct collector call
    decl_file = tmp_path / "proto.h"
    decl_file.write_text("int proto_only(int x, const char *s);\n", encoding="utf-8")
    idx = ci.Index.create()
    tu = idx.parse(str(decl_file), args=["-x", "c", "-std=gnu17"])
    decl_cursor = next(c for c in tu.cursor.get_children() if c.kind == ci.CursorKind.FUNCTION_DECL)
    meta = collect_function_metadata(decl_cursor, kind="function", file_path=str(decl_file))
    assert meta.source_metadata is not None
    assert meta.source_metadata.has_body is False
    assert meta.source_metadata.body_availability is MetadataAvailability.NOT_APPLICABLE
    assert meta.source_metadata.source_body is None
    assert len(meta.parameters_info) == 2

    # 2. Macro-expanded body braces
    macro_code = (
        "#define MK_BODY(x) { return (x) + 1; }\n"
        "int macro_fn(int a) MK_BODY(a)\n"
    )
    (_fr, funcs), _ = _run_code(tmp_path, "macro_body.c", macro_code, Language.C)
    assert len(funcs) == 1
    sm = funcs[0].source_metadata
    assert sm is not None
    assert sm.is_macro_expanded is True
    assert sm.body_availability in (MetadataAvailability.PARTIAL, MetadataAvailability.UNAVAILABLE)


def test_configuration_variants_preserve_metadata_and_backward_compatibility(tmp_path):
    code = """
#ifdef USE_DOUBLE
typedef double num_t;
#else
typedef int num_t;
#endif
num_t compute(num_t x) {
    if (x > 0) {
        return x;
    }
    return 0;
}
"""
    p = tmp_path / "cfg.c"
    p.write_text(code, encoding="utf-8")
    sf = StagedFile("cfg.c", p, Language.C, size=p.stat().st_size)
    engine = ComplexityEngine()
    engine.begin_project([sf], [sf], BuildSettings(explore_configurations=True))
    fr, funcs = engine.analyze_file(p, "cfg.c", Language.C)

    assert len(funcs) == 1
    fn = funcs[0]
    # Both configurations produce CCN=2 and are merged, but configuration_metadata keeps both!
    assert fn.ccn == 2
    assert len(fn.configuration_metadata) == 2
    cfgs = list(fn.configuration_metadata.values())
    types_seen = {c.return_type_info.canonical_type for c in cfgs if c.return_type_info}
    assert types_seen == {"int", "double"}

    # Normalization and Excel compatibility
    df = results_to_dataframe(funcs)
    assert len(df) == 1
    assert flag_duplicates(funcs) == 0

    excel_row = FunctionResult(
        file="legacy.c", function="f", ccn=3, language="C", engine="Imported report", origin="excel"
    )
    assert excel_row.usr is None
    assert excel_row.usr_availability is MetadataAvailability.NOT_APPLICABLE
    assert excel_row.source_metadata is None
    assert excel_row.parameters_info == []
