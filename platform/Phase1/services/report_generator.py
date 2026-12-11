"""Excel, CSV, and canonical JSON report generation.

Reports are snapshots: values are written as computed by the application
(not live formulas) so they open identically in any spreadsheet program.
Unavailable values are written as 'N/A' in tabular exports and ``null`` in JSON."""
from __future__ import annotations

import csv
import dataclasses
import enum
import io
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from core.result_normalizer import average_complexity, fmt_optional
from core.threshold_manager import apply_threshold, count_by_status
from models.analysis_result import AnalysisRun, AnalysisStatus, FunctionResult, ThresholdConfig, ThresholdStatus

FONT = "Arial"
JSON_SCHEMA_VERSION = "1.0.0"
_EXCEL_MAX_CELL = 32700
_HEADER_FILL = PatternFill("solid", start_color="1F3A5F")
_VIOLATION_FILL = PatternFill("solid", start_color="FDE9E7")
DETAIL_COLUMNS = ["File", "Function", "Start Line", "End Line", "Complexity", "Lines of Code", "Parameters",
                  "Token Count", "Status", "Language", "Engine", "Analysis Status", "Warnings"]
# Added by the compiler-aware engine (appended, so existing column positions are unchanged).
EXTRA_COLUMNS = ["Signature", "Configuration", "Function ID", "Notes"]
METADATA_CSV_COLUMNS = ["Clang USR", "Return Type", "Source SHA-256", "Branch Count",
                        "Call Count", "Variable Count", "Type Count", "Metadata JSON"]


def sanitize_cell(value: Any) -> Any:
    """CSV only: neutralise formula injection when the file is opened in a spreadsheet.
    (In .xlsx, string cells are stored as text, so only the data type is forced.)"""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _excel_safe(value: Any) -> Any:
    if isinstance(value, str) and len(value) > _EXCEL_MAX_CELL:
        return value[:_EXCEL_MAX_CELL - 60] + "... [TRUNCATED; see JSON export for complete text]"
    return value


def _serialize_value(obj: Any) -> Any:
    if isinstance(obj, enum.Enum):
        return obj.value
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    if dataclasses.is_dataclass(obj):
        return {f.name: _serialize_value(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, (list, tuple)):
        return [_serialize_value(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): _serialize_value(v) for k, v in obj.items()}
    return obj


def _has_structured_metadata(results: Sequence[FunctionResult]) -> bool:
    return any(
        r.origin == "source" and (
            r.usr is not None
            or r.source_metadata is not None
            or r.return_type_info is not None
            or bool(r.parameters_info)
            or bool(r.branch_facts)
            or bool(r.call_dependencies)
            or bool(r.variable_dependencies)
            or bool(r.type_dependencies)
        )
        for r in results
    )


def build_json_dict(run: AnalysisRun, cfg: ThresholdConfig) -> Dict[str, Any]:
    """Canonical structured JSON representation of an AnalysisRun (no Clang re-runs)."""
    results = apply_threshold(run.functions, cfg)
    counts = count_by_status(results)
    avg = average_complexity(results)
    return {
        "schema_version": JSON_SCHEMA_VERSION,
        "project_name": run.project_name,
        "origin": run.origin,
        "engine": run.engine,
        "engine_version": run.engine_version,
        "created_at": run.created_at.isoformat(),
        "selected_languages": list(run.selected_languages),
        "files_uploaded": run.files_uploaded,
        "files_analyzed": run.files_analyzed,
        "files_failed": run.files_failed,
        "duration_s": round(run.duration_s, 6),
        "threshold": {
            "value": cfg.value,
            "rule": cfg.rule_text(),
        },
        "summary": {
            "functions_total": len(results),
            "exceeds_threshold": counts[ThresholdStatus.EXCEEDS],
            "within_threshold": counts[ThresholdStatus.WITHIN],
            "not_analyzed": counts[ThresholdStatus.NOT_ANALYZED],
            "analysis_warning": counts[ThresholdStatus.WARNING],
            "average_complexity": round(avg, 4) if avg is not None else None,
        },
        "notes": list(run.notes),
        "errors": list(run.errors),
        "details": {str(k): _serialize_value(v) for k, v in run.details.items() if not str(k).startswith("_")},
        "file_results": [_serialize_value(f) for f in run.file_results],
        "skipped": [_serialize_value(s) for s in run.skipped],
        "functions": [_serialize_value(r) for r in results],
    }


def build_json(run: AnalysisRun, cfg: ThresholdConfig) -> bytes:
    """UTF-8 canonical JSON export preserving all existing and Stage 2-4 metadata."""
    return (json.dumps(build_json_dict(run, cfg), ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def function_rows(results: Iterable[FunctionResult]) -> List[List[Any]]:
    return [[
        fmt_optional(r.file), r.function, fmt_optional(r.start_line), fmt_optional(r.end_line),
        fmt_optional(r.ccn), fmt_optional(r.nloc), fmt_optional(r.parameters), fmt_optional(r.token_count),
        r.threshold_status.value, fmt_optional(r.language), r.engine, r.analysis_status.value,
        "; ".join(r.warnings),
        fmt_optional(r.signature), fmt_optional(r.configuration), fmt_optional(r.function_id), "; ".join(r.notes),
    ] for r in results]


def _compact_metadata_json(r: FunctionResult) -> str:
    payload = {
        "usr": r.usr,
        "return_type": _serialize_value(r.return_type_info) if r.return_type_info else None,
        "parameters": _serialize_value(r.parameters_info),
        "source_sha256": r.source_metadata.file_sha256 if r.source_metadata else None,
        "branch_count": len(r.branch_facts),
        "call_count": len(r.call_dependencies),
        "variable_count": len(r.variable_dependencies),
        "type_count": len(r.type_dependencies),
        "configurations": sorted(r.configuration_metadata.keys()),
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def build_csv(run: AnalysisRun, cfg: ThresholdConfig, *, include_metadata: Optional[bool] = None) -> bytes:
    """UTF-8 (with BOM, so Excel detects the encoding) function-level CSV."""
    results = apply_threshold(run.functions, cfg)
    with_meta = _has_structured_metadata(results) if include_metadata is None else include_metadata
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    header = DETAIL_COLUMNS + ["Threshold"] + EXTRA_COLUMNS + (METADATA_CSV_COLUMNS if with_meta else [])
    writer.writerow(header)
    n = len(DETAIL_COLUMNS)
    for r, row in zip(results, function_rows(results)):
        base = [sanitize_cell(v) for v in row[:n]] + [cfg.value] + [sanitize_cell(v) for v in row[n:]]
        if with_meta:
            ret_str = r.return_type_info.type_spelling if (r.return_type_info and r.return_type_info.type_spelling) else None
            sha_str = r.source_metadata.file_sha256 if r.source_metadata else None
            extra = [
                fmt_optional(r.usr),
                fmt_optional(ret_str),
                fmt_optional(sha_str),
                len(r.branch_facts),
                len(r.call_dependencies),
                len(r.variable_dependencies),
                len(r.type_dependencies),
                _compact_metadata_json(r),
            ]
            base.extend(sanitize_cell(v) for v in extra)
        writer.writerow(base)
    return buf.getvalue().encode("utf-8-sig")


def _write_table(ws, headers: Sequence[str], rows: Sequence[Sequence[Any]], *, widths: Dict[int, int] = None,
                 highlight_col: int = 0) -> None:
    ws.append(list(headers))
    for cell in ws[1]:
        cell.font = Font(name=FONT, bold=True, color="FFFFFF")
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for row in rows:
        ws.append([_excel_safe(v) for v in row])
        for cell in ws[ws.max_row]:
            cell.font = Font(name=FONT)
            if cell.data_type == "f":                 # never keep a user string as a formula
                cell.data_type = "s"
        if highlight_col and row[highlight_col - 1] == ThresholdStatus.EXCEEDS.value:
            for cell in ws[ws.max_row]:
                cell.fill = _VIOLATION_FILL
    ws.freeze_panes = "A2"
    if rows:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{ws.max_row}"
    for i, header in enumerate(headers, start=1):
        longest = max([len(str(header))] + [len(str(r[i - 1])) for r in rows[:300] if i - 1 < len(r)])
        ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(i, min(max(longest + 2, 10), 60))


def _key_values(ws, pairs: Sequence[Sequence[Any]]) -> None:
    for key, value in pairs:
        ws.append([key, _excel_safe(value)])
        ws.cell(ws.max_row, 1).font = Font(name=FONT, bold=True)
        ws.cell(ws.max_row, 2).font = Font(name=FONT)
        ws.cell(ws.max_row, 2).alignment = Alignment(wrap_text=True, vertical="top")
        if ws.cell(ws.max_row, 2).data_type == "f":
            ws.cell(ws.max_row, 2).data_type = "s"
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 90


def _append_metadata_sheets(wb: Workbook, results: Sequence[FunctionResult]) -> None:
    # 1. Function Metadata
    meta_rows = []
    param_rows = []
    branch_rows = []
    call_rows = []
    var_rows = []
    type_rows = []
    body_rows = []

    for r in results:
        fid = fmt_optional(r.function_id)
        sm = r.source_metadata
        rt = r.return_type_info
        dr = sm.declaration_range if sm else None
        br = sm.body_range if sm else None
        meta_rows.append([
            fid, fmt_optional(r.file), r.function,
            fmt_optional(r.usr), r.usr_availability.value,
            fmt_optional(rt.type_spelling if rt else None),
            fmt_optional(rt.canonical_type if rt else None),
            rt.availability.value if rt else "unavailable",
            fmt_optional(sm.file_sha256 if sm else None),
            fmt_optional(dr.start_offset if dr else None),
            fmt_optional(dr.end_offset if dr else None),
            fmt_optional(br.start_offset if br else None),
            fmt_optional(br.end_offset if br else None),
            sm.body_availability.value if sm else "unavailable",
            len(r.branch_facts), len(r.call_dependencies),
            len(r.variable_dependencies), len(r.type_dependencies),
            "; ".join(sorted(r.configuration_metadata.keys())) or fmt_optional(r.configuration),
        ])
        for p in r.parameters_info:
            pr = p.source_range
            param_rows.append([
                fid, p.index, p.name or "(unnamed)", p.type_spelling, fmt_optional(p.canonical_type),
                p.type_category, p.is_pointer, p.is_lvalue_reference, p.is_rvalue_reference,
                p.is_array, p.is_function_pointer, p.is_const, p.is_volatile, p.is_restrict,
                p.has_default_argument, fmt_optional(p.default_argument),
                fmt_optional(pr.start_line if pr else None),
                fmt_optional(pr.end_line if pr else None),
                p.availability.value,
            ])
        for b in r.branch_facts:
            bsr = b.source_range
            branch_rows.append([
                fid, b.fact_id, b.construct_kind, b.origin.value, b.ccn_status.value,
                b.counts_as_ccn_decision, b.excluded_from_ccn, b.is_compile_time,
                fmt_optional(b.condition.text if b.condition else None),
                b.condition.availability.value if b.condition else "unavailable",
                fmt_optional(b.macro_provenance.macro_name if b.macro_provenance else None),
                fmt_optional(f"{b.case_range.lower_expr} ... {b.case_range.upper_expr}" if (b.case_range and b.case_range.is_range) else None),
                fmt_optional(b.parent_fact_id),
                fmt_optional(bsr.start_line if bsr else None),
                fmt_optional(bsr.end_line if bsr else None),
                fmt_optional(b.configuration),
            ])
        for c in r.call_dependencies:
            csr = c.source_range
            call_rows.append([
                fid, c.call_id, c.operation_kind.value, c.target.callee_name,
                fmt_optional(c.target.qualified_name), fmt_optional(c.target.callee_usr),
                c.dispatch_kind.value, c.call_resolution_status.value, c.target_scope.value,
                c.definition_presence.value, c.classification.value, c.argument_count,
                fmt_optional(csr.start_line if csr else None),
                fmt_optional(csr.end_line if csr else None),
                fmt_optional(c.configuration), fmt_optional(c.reason),
            ])
        for v in r.variable_dependencies:
            vd = v.declaration
            drng = vd.declaration_range
            usages = "; ".join(sorted({ref.usage_kind.value for ref in v.references}))
            cond_use = any(ref.used_in_condition for ref in v.references)
            var_rows.append([
                fid, v.dependency_id, vd.name, fmt_optional(vd.usr), vd.scope.value,
                vd.type_spelling, fmt_optional(vd.canonical_type), vd.ownership.value,
                usages, len(v.references), cond_use,
                fmt_optional(drng.start_line if drng else None),
                fmt_optional(v.configuration), v.availability.value,
            ])
        for t in r.type_dependencies:
            type_rows.append([
                fid, t.dependency_id, t.type_spelling, fmt_optional(t.canonical_type),
                t.type_category, fmt_optional(t.decl_name), fmt_optional(t.decl_usr),
                t.is_typedef, fmt_optional(t.underlying_type), t.pointer_depth,
                fmt_optional(t.reference_kind), fmt_optional(t.array_size),
                "; ".join(t.template_arguments), "; ".join(t.base_classes),
                t.is_incomplete, t.ownership.value, len(t.references),
                fmt_optional(t.configuration), t.availability.value,
            ])
        body_text = sm.source_body if (sm and sm.source_body is not None) else None
        is_trunc = bool(body_text is not None and len(body_text) > _EXCEL_MAX_CELL)
        body_rows.append([
            fid, fmt_optional(r.file), r.function,
            fmt_optional(sm.file_sha256 if sm else None),
            sm.body_availability.value if sm else "unavailable",
            len(body_text) if body_text is not None else 0,
            "Yes (see JSON export)" if is_trunc else "No",
            fmt_optional(body_text),
        ])

    _write_table(wb.create_sheet("Function Metadata"), [
        "Function ID", "File", "Function", "Clang USR", "USR Availability",
        "Return Type", "Canonical Return Type", "Return Availability",
        "Source SHA-256", "Decl Start Offset", "Decl End Offset",
        "Body Start Offset", "Body End Offset", "Body Availability",
        "Branches", "Calls", "Variables", "Types", "Configurations",
    ], meta_rows)
    _write_table(wb.create_sheet("Parameters"), [
        "Function ID", "Index", "Name", "Type", "Canonical Type", "Category",
        "Pointer", "LValue Ref", "RValue Ref", "Array", "Function Pointer",
        "Const", "Volatile", "Restrict", "Has Default", "Default Arg",
        "Start Line", "End Line", "Availability",
    ], param_rows)
    _write_table(wb.create_sheet("Branches and Conditions"), [
        "Function ID", "Fact ID", "Construct", "Origin", "CCN Status",
        "Counts CCN", "Excluded", "Compile Time", "Condition",
        "Condition Availability", "Macro Name", "Case Range",
        "Parent Fact ID", "Start Line", "End Line", "Configuration",
    ], branch_rows)
    _write_table(wb.create_sheet("Function Calls"), [
        "Caller Function ID", "Call ID", "Operation Kind", "Callee Name",
        "Qualified Name", "Callee USR", "Dispatch Kind", "Resolution Status",
        "Target Scope", "Definition Presence", "Legacy Classification",
        "Arg Count", "Start Line", "End Line", "Configuration", "Reason",
    ], call_rows)
    _write_table(wb.create_sheet("Variable Dependencies"), [
        "Function ID", "Dependency ID", "Variable", "USR", "Scope",
        "Type", "Canonical Type", "Ownership", "Usage Kinds", "Ref Count",
        "Condition Use", "Decl Line", "Configuration", "Availability",
    ], var_rows)
    _write_table(wb.create_sheet("Type Dependencies"), [
        "Function ID", "Dependency ID", "Type", "Canonical Type", "Category",
        "Decl Name", "Decl USR", "Is Typedef", "Underlying Type",
        "Pointer Depth", "Ref Kind", "Array Size", "Template Args",
        "Base Classes", "Incomplete", "Ownership", "Ref Count",
        "Configuration", "Availability",
    ], type_rows)
    _write_table(wb.create_sheet("Source Bodies"), [
        "Function ID", "File", "Function", "Source SHA-256", "Body Availability",
        "Char Length", "Truncated", "Source Body",
    ], body_rows)


def build_workbook(run: AnalysisRun, cfg: ThresholdConfig, *, include_metadata: Optional[bool] = None) -> bytes:
    results = apply_threshold(run.functions, cfg)
    counts = count_by_status(results)
    avg = average_complexity(results)
    violations = [r for r in results if r.threshold_status is ThresholdStatus.EXCEEDS]
    warned = [r for r in results if r.warnings]
    failed_or_warned_files = [f for f in run.file_results if f.status is not AnalysisStatus.SUCCESS]
    is_source = run.origin == "source"

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Cyclomatic Complexity Report"])
    ws["A1"].font = Font(name=FONT, bold=True, size=14)
    pairs: List[Sequence[Any]] = [
        ("Project name", run.project_name),
        ("Analysis date and time", run.created_at.strftime("%Y-%m-%d %H:%M:%S")),
        ("Input type", "Source code analysis" if is_source else "Imported Excel report"),
        ("Analysis engine", f"{run.engine} {run.engine_version}".strip()),
        ("Selected languages", ", ".join(run.selected_languages) or "N/A"),
        ("Threshold", cfg.value),
        ("Rule", cfg.rule_text()),
        ("Files uploaded", run.files_uploaded if is_source else "N/A"),
        ("Files analysed", run.files_analyzed if is_source else "N/A"),
        ("Files failed", run.files_failed if is_source else "N/A"),
        ("Files skipped", len(run.skipped) if is_source else "N/A"),
        ("Functions detected" if is_source else "Functions imported", len(results)),
        ("Functions exceeding threshold", counts[ThresholdStatus.EXCEEDS]),
        ("Functions within threshold", counts[ThresholdStatus.WITHIN]),
        ("Functions not analysed / with analysis warning", f"{counts[ThresholdStatus.NOT_ANALYZED]} / {counts[ThresholdStatus.WARNING]}"),
        ("Average complexity", round(avg, 2) if avg is not None else "N/A"),
        ("Analysis duration (s)", round(run.duration_s, 3)),
    ]
    ws.append([])
    _key_values(ws, pairs)
    ws.append([])
    _key_values(ws, [("Notes", " | ".join(run.notes + run.errors) or "None"),
                     ("N/A", "Value unavailable from the analysis engine or the imported report.")])

    ws = wb.create_sheet("Function Details")
    _write_table(ws, DETAIL_COLUMNS + EXTRA_COLUMNS, function_rows(results), highlight_col=9)

    ws = wb.create_sheet("Threshold Violations")
    _write_table(ws, DETAIL_COLUMNS + EXTRA_COLUMNS, function_rows(sorted(violations, key=lambda r: -(r.ccn or 0))), highlight_col=9)

    ws = wb.create_sheet("Analysis Warnings")
    warning_rows: List[List[Any]] = [[f.path, "(file)", "File failed" if f.status is AnalysisStatus.FAILED else "File warning",
                                      f.error or "; ".join(f.warnings)] for f in failed_or_warned_files]
    warning_rows += [[fmt_optional(r.file), r.function, "Function warning", "; ".join(r.warnings)] for r in warned]
    warning_rows += [["(run)", "", "Error", e] for e in run.errors]
    _write_table(ws, ["File", "Function", "Type", "Message"], warning_rows)

    if is_source:
        ws = wb.create_sheet("File Status")
        _write_table(ws, ["File", "Language", "Functions", "Analysis Status", "Build Basis", "Configurations", "Notes"],
                     [[f.path, fmt_optional(f.language), f.function_count, f.status.value, fmt_optional(f.build_basis),
                       "; ".join(f.configurations), f.error or "; ".join(f.warnings)] for f in run.file_results])

    ws = wb.create_sheet("Skipped Files")
    _write_table(ws, ["File", "Category", "Reason"], [[s.path, s.category, s.reason] for s in run.skipped])

    ws = wb.create_sheet("Configuration")
    _key_values(ws, [
        ("Threshold value", cfg.value), ("Rule", cfg.rule_text()),
        ("Engine", run.engine), ("Engine version", run.engine_version),
        ("Selected languages", ", ".join(run.selected_languages) or "N/A"),
        *[(str(k), v) for k, v in run.details.items() if not str(k).startswith("_")],
    ])

    with_meta = _has_structured_metadata(results) if include_metadata is None else include_metadata
    if with_meta:
        _append_metadata_sheets(wb, results)

    if not is_source:
        ws = wb.create_sheet("Imported Original Data")
        columns = list(run.details.get("_original_columns", []))
        rows = [[r.original_data.get(c) for c in columns] for r in run.functions]
        _write_table(ws, columns or ["(no columns)"], rows)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
