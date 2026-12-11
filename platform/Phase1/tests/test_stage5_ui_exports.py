"""Stage 5 tests: Function Inspector UI and complete structured JSON/Excel/CSV exports."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

from core.complexity import BuildSettings, ComplexityEngine
from models.analysis_result import (
    AnalysisRun,
    AnalysisStatus,
    ConfigFunctionMetadata,
    FileResult,
    FunctionResult,
    Language,
    MetadataAvailability,
    SourceMetadata,
    StagedFile,
    ThresholdConfig,
)
from services.report_generator import (
    build_csv,
    build_json,
    build_json_dict,
    build_workbook,
)


def _analyze_cpp(tmp_path: Path, code: str, filename: str = "sample.cpp",
                 flags: list[str] | None = None, config: str | None = None) -> AnalysisRun:
    p = tmp_path / filename
    p.write_text(code, encoding="utf-8")
    lang = Language.C if filename.endswith(".c") else Language.CPP
    sf = StagedFile(filename, p, lang, size=p.stat().st_size)
    engine = ComplexityEngine()
    engine.begin_project([sf], [sf], BuildSettings(user_flags=list(flags or []), explore_configurations=False))
    fr, funcs = engine.analyze_file(sf.disk_path, sf.display_path, sf.language)
    return AnalysisRun(
        project_name="test_proj",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        origin="source",
        engine="clang",
        engine_version="18.1.1",
        functions=list(funcs),
        file_results=[fr],
    )


def test_json_export_schema_and_complete_metadata(tmp_path: Path) -> None:
    code = """
typedef int MyInt;
int global_val = 42;

MyInt helper(MyInt x) {
    return x + 1;
}

MyInt compute(MyInt a, const MyInt *ptr) {
    // Unicode comment: αβγδε — temperature check
    MyInt local = global_val;
    if (a > 0 && ptr != nullptr) {
        local = helper(*ptr);
    }
    return local;
}
"""
    run = _analyze_cpp(tmp_path, code)
    cfg = ThresholdConfig(5)
    raw = build_json(run, cfg)
    assert isinstance(raw, bytes)
    payload = json.loads(raw.decode("utf-8"))

    assert payload["schema_version"] == "1.0.0"
    assert payload["origin"] == "source"
    assert payload["threshold"]["value"] == 5
    assert payload["summary"]["functions_total"] == 2
    assert len(payload["functions"]) == 2

    fn = next(f for f in payload["functions"] if f["function"] == "compute")
    assert fn["usr"]
    assert fn["usr_availability"] == "available"
    assert len(fn["parameters_info"]) == 2
    assert fn["parameters_info"][0]["name"] == "a"
    assert fn["parameters_info"][1]["is_pointer"] is True
    assert fn["return_type_info"]["type_spelling"] == "MyInt"
    assert fn["return_type_info"]["canonical_type"] == "int"
    assert fn["source_metadata"]["file_sha256"]
    assert "αβγδε" in fn["source_metadata"]["source_body"]
    assert len(fn["branch_facts"]) >= 1
    assert any(c["target"]["callee_name"] == "helper" for c in fn["call_dependencies"])
    assert any(v["declaration"]["name"] == "local" for v in fn["variable_dependencies"])
    assert any(t["type_spelling"] == "MyInt" and t["is_typedef"] for t in fn["type_dependencies"])

    # Deterministic: calling build_json twice yields identical bytes
    assert build_json(run, cfg) == raw


def test_excel_structured_sheets_and_long_body_truncation(tmp_path: Path) -> None:
    padding = "\n".join(f"    acc += {i};" for i in range(2200))
    code = f"""
int long_func(int x) {{
    int acc = x;
    if (x > 0) {{
{padding}
    }}
    return acc;
}}
"""
    run = _analyze_cpp(tmp_path, code, filename="long.c")
    cfg = ThresholdConfig(5)
    body = run.functions[0].source_metadata.source_body
    assert body is not None and len(body) > 32767

    xlsx_bytes = build_workbook(run, cfg)
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    for expected_sheet in [
        "Summary", "Function Details", "Threshold Violations",
        "Analysis Warnings", "File Status", "Skipped Files",
        "Function Metadata", "Parameters", "Branches and Conditions",
        "Function Calls", "Variable Dependencies", "Type Dependencies", "Source Bodies",
    ]:
        assert expected_sheet in wb.sheetnames

    # Check Source Bodies truncation indicator vs full JSON body
    sb_rows = list(wb["Source Bodies"].iter_rows(values_only=True))
    sb_head = sb_rows[0]
    sb_row = sb_rows[1]
    assert sb_row[sb_head.index("Function ID")] == run.functions[0].function_id
    assert sb_row[sb_head.index("Char Length")] == len(body)
    assert sb_row[sb_head.index("Truncated")] == "Yes (see JSON export)"
    assert len(sb_row[sb_head.index("Source Body")]) <= 32767

    # JSON export preserves the entire untruncated source body
    json_data = build_json_dict(run, cfg)
    assert json_data["functions"][0]["source_metadata"]["source_body"] == body


def test_csv_preserves_existing_columns_and_appends_metadata(tmp_path: Path) -> None:
    code = """
int add(int a, int b) {
    if (a > 0) return a + b;
    return b;
}
"""
    run = _analyze_cpp(tmp_path, code, filename="add.c")
    csv_bytes = build_csv(run, ThresholdConfig(5))
    text = csv_bytes.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    header = rows[0]

    from services.report_generator import DETAIL_COLUMNS, EXTRA_COLUMNS, METADATA_CSV_COLUMNS

    assert header == DETAIL_COLUMNS + ["Threshold"] + EXTRA_COLUMNS + METADATA_CSV_COLUMNS

    data_row = rows[1]
    meta_json = json.loads(data_row[header.index("Metadata JSON")])
    assert "parameters" in meta_json
    assert "branch_count" in meta_json


def test_exports_do_not_rerun_clang(monkeypatch, tmp_path: Path) -> None:
    run = _analyze_cpp(tmp_path, "int f(int x) { return x > 0 ? x : -x; }\n", filename="f.c")
    cfg = ThresholdConfig(5)

    def _forbid(*args, **kwargs):
        raise AssertionError("Clang must not be re-invoked during export!")

    monkeypatch.setattr(ComplexityEngine, "analyze_file", _forbid)

    assert build_json(run, cfg)
    assert build_workbook(run, cfg)
    assert build_csv(run, cfg)


def test_multiconfig_metadata_preserved_in_json_and_excel() -> None:
    f_debug = FunctionResult(
        file="src/a.c", function="foo", ccn=2, language="C", engine="clang",
        start_line=1, end_line=5, parameters=1, configuration="Debug",
        function_id="src/a.c::foo@1",
        usr="c:@F@foo#", usr_availability=MetadataAvailability.AVAILABLE,
        source_metadata=SourceMetadata(
            file_sha256="abc123", source_body="int foo(int x) { return x; }",
            has_body=True, body_availability=MetadataAvailability.AVAILABLE,
            sha256_availability=MetadataAvailability.AVAILABLE,
        ),
        configuration_metadata={
            "Debug": ConfigFunctionMetadata(configuration="Debug", usr="c:@F@foo#D"),
            "Release": ConfigFunctionMetadata(configuration="Release", usr="c:@F@foo#R"),
        },
    )
    run = AnalysisRun(
        project_name="multi",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        origin="source",
        engine="clang",
        engine_version="18.1.1",
        functions=[f_debug],
        file_results=[FileResult(path="src/a.c", language="C", status=AnalysisStatus.SUCCESS)],
    )
    cfg = ThresholdConfig(5)
    payload = build_json_dict(run, cfg)
    cfgs = payload["functions"][0]["configuration_metadata"]
    assert set(cfgs.keys()) == {"Debug", "Release"}
    assert cfgs["Debug"]["usr"] == "c:@F@foo#D"
    assert cfgs["Release"]["usr"] == "c:@F@foo#R"

    wb = load_workbook(io.BytesIO(build_workbook(run, cfg)))
    meta_rows = list(wb["Function Metadata"].iter_rows(values_only=True))
    assert "Debug; Release" in meta_rows[1]


def test_ui_inspector_10_sections_and_json_download(tmp_path: Path) -> None:
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=60)
    at.run()
    assert not at.exception

    # Inject a rich AnalysisRun into session_state and verify inspector + JSON export
    run = _analyze_cpp(
        tmp_path,
        "int helper(int y) { return y; }\n"
        "int inspect_me(int x) { int z = x; if (z > 0) return helper(z); return 0; }\n",
        filename="inspect.c",
    )
    at.session_state["src_run"] = run
    at.run()
    assert not at.exception

    # Verify all 10 inspector tabs exist
    tab_labels = [t.label for t in at.tabs]
    for expected_tab in [
        "1. Identity & Complexity",
        "2. Parameters & Return",
        "3. Source & Provenance",
        "4. Source Body",
        "5. Branches & Conditions",
        "6. Function Calls",
        "7. Variables",
        "8. Types",
        "9. Configurations",
        "10. Availability & Warnings",
    ]:
        assert expected_tab in tab_labels

    # Verify code block renders source body safely (via st.code, not raw HTML)
    assert any("return" in c.value for c in at.code)

    # Prepare reports and verify JSON export button and valid JSON output
    at.button(key="src_prepare").click().run()
    assert not at.exception
    assert len(at.get("download_button")) == 3
    _, json_bytes = at.session_state["src_export_json"]
    parsed = json.loads(json_bytes.decode("utf-8"))
    assert parsed["schema_version"] == "1.0.0"
    assert len(parsed["functions"]) == 2
