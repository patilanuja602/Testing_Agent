"""Result dashboard shared by the source-code and Excel workflows."""
from __future__ import annotations

from typing import List

import streamlit as st

from core.result_normalizer import average_complexity, results_to_dataframe
from core.threshold_manager import apply_threshold, count_by_status
from models.analysis_result import AnalysisRun, AnalysisStatus, FunctionResult, ThresholdConfig, ThresholdStatus
from services.report_generator import build_csv, build_json, build_workbook


def render_run(run: AnalysisRun, cfg: ThresholdConfig, key: str) -> None:
    results = apply_threshold(run.functions, cfg)
    _render_messages(run)
    _render_summary(run, results, cfg)
    tabs = st.tabs(["Functions", "Analysis warnings", "Files" if run.origin == "source" else "Imported rows", "Skipped", "Export"])
    with tabs[0]:
        _render_function_table(results, key)
    with tabs[1]:
        _render_warnings(run, results)
    with tabs[2]:
        _render_files(run)
    with tabs[3]:
        _render_skipped(run)
    with tabs[4]:
        _render_exports(run, cfg, key)


def _render_messages(run: AnalysisRun) -> None:
    for err in run.errors:
        st.error(err)
    for note in run.notes:
        st.warning(note)


def _render_summary(run: AnalysisRun, results: List[FunctionResult], cfg: ThresholdConfig) -> None:
    counts = count_by_status(results)
    avg = average_complexity(results)
    warning_items = (sum(1 for f in run.file_results if f.status is not AnalysisStatus.SUCCESS)
                     + sum(1 for r in results if r.warnings))
    st.caption(cfg.rule_text())
    row1 = st.columns(5)
    if run.origin == "source":
        row1[0].metric("Files uploaded", run.files_uploaded)
        row1[1].metric("Files analyzed", run.files_analyzed)
        row1[2].metric("Files skipped", len(run.skipped))
        row1[3].metric("Files failed", run.files_failed)
    else:
        row1[0].metric("Rows imported", len(results))
        row1[1].metric("Rows skipped", len(run.skipped))
        row1[2].metric("Worksheet", run.details.get("Worksheet", "-"))
    row1[4].metric("Analysis time", f"{run.duration_s:.2f} s")
    row2 = st.columns(5)
    row2[0].metric("Functions detected" if run.origin == "source" else "Functions imported", len(results))
    row2[1].metric("Exceeding threshold", counts[ThresholdStatus.EXCEEDS])
    row2[2].metric("Within threshold", counts[ThresholdStatus.WITHIN])
    row2[3].metric("Analysis warnings", warning_items)
    row2[4].metric("Average complexity", f"{avg:.2f}" if avg is not None else "n/a")


def _render_function_table(results: List[FunctionResult], key: str) -> None:
    if not results:
        st.info("No functions to display.")
        return
    languages = sorted({r.language for r in results if r.language})
    files = sorted({r.file for r in results if r.file})
    values = [r.ccn for r in results if r.ccn is not None]

    c1, c2, c3 = st.columns(3)
    query = c1.text_input("Search file or function", key=f"{key}_q").strip().lower()
    sel_lang = c2.multiselect("Language", languages, key=f"{key}_lang")
    sel_status = c3.multiselect("Status", [s.value for s in ThresholdStatus], key=f"{key}_status")
    c4, c5 = st.columns(2)
    sel_files = c4.multiselect("File", files, key=f"{key}_files")
    rng = None
    if values and min(values) < max(values):
        rng = c5.slider("Complexity range", min(values), max(values), (min(values), max(values)), key=f"{key}_rng")

    def keep(r: FunctionResult) -> bool:
        if query and query not in f"{r.file or ''} {r.function}".lower():
            return False
        if sel_lang and r.language not in sel_lang:
            return False
        if sel_status and r.threshold_status.value not in sel_status:
            return False
        if sel_files and r.file not in sel_files:
            return False
        if rng and r.ccn is not None and not (rng[0] <= r.ccn <= rng[1]):
            return False
        if rng and r.ccn is None and rng != (min(values), max(values)):
            return False
        return True

    shown = [r for r in results if keep(r)]
    st.caption(f"Showing {len(shown)} of {len(results)} functions. Click a column header to sort. "
               "Empty cells mean the value is unavailable.")
    df = results_to_dataframe(shown)
    st.dataframe(df, hide_index=True)

    if shown:
        st.markdown("##### Inspect a function")
        idx = st.selectbox(
            "Function", list(range(len(shown))), key=f"{key}_inspect",
            format_func=lambda i: f"{shown[i].file or 'unknown file'} · {shown[i].function} · "
                                  f"CCN {shown[i].ccn if shown[i].ccn is not None else 'n/a'}")
        _render_detail(shown[idx])


def _as_rows(values: dict) -> list:
    return [{"Property": k, "Value": str(v)} for k, v in values.items()]


def _fmt_range(sr: object) -> str:
    if sr is None:
        return "unavailable"
    avail = getattr(getattr(sr, "availability", None), "value", None)
    if avail and avail != "available":
        reason = getattr(sr, "reason", None)
        return f"{avail} ({reason})" if reason else avail
    f = getattr(sr, "file", None) or ""
    sl = getattr(sr, "start_line", None)
    sc = getattr(sr, "start_col", None)
    el = getattr(sr, "end_line", None)
    ec = getattr(sr, "end_col", None)
    so = getattr(sr, "start_offset", None)
    eo = getattr(sr, "end_offset", None)
    loc = f"{f}:{sl}:{sc}-{el}:{ec}" if sl is not None else f
    if so is not None and eo is not None:
        return f"{loc} [bytes {so}..{eo})"
    return loc or "unavailable"


def _code_language(lang: Optional[str]) -> str:
    if lang and lang.strip().lower() in ("c++", "cpp"):
        return "cpp"
    return "c"


def _render_availability_banner(label: str, avail: object, reason: Optional[str]) -> None:
    val = getattr(avail, "value", str(avail)) if avail is not None else "unavailable"
    msg = f"{label} availability: **{val}**"
    if reason:
        msg += f" — {reason}"
    st.caption(msg)


def _render_detail(r: FunctionResult) -> None:
    na = "unavailable"
    tabs = st.tabs([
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
    ])

    # 1. Function identity and complexity
    with tabs[0]:
        left, right = st.columns(2)
        left.dataframe(_as_rows({
            "File": r.file or na,
            "Function": r.function,
            "Long name": r.long_name or na,
            "Signature": r.signature or na,
            "Language": r.language or na,
            "Kind": r.kind or na,
            "Engine": r.engine,
            "Origin": r.origin,
            "Configuration": r.configuration or na,
            "Function ID": r.function_id or na,
            "USR": r.usr or na,
        }), hide_index=True)
        right.dataframe(_as_rows({
            "Complexity": r.ccn if r.ccn is not None else na,
            "Threshold status": r.threshold_status.value,
            "Analysis status": r.analysis_status.value,
            "Start line": r.start_line if r.start_line is not None else na,
            "End line": r.end_line if r.end_line is not None else na,
            "Lines of code": r.nloc if r.nloc is not None else na,
            "Parameters": r.parameters if r.parameters is not None else na,
            "Tokens": r.token_count if r.token_count is not None else na,
            "Threshold in report": r.imported_threshold if r.imported_threshold is not None else na,
        }), hide_index=True)

    # 2. Parameters and return type
    with tabs[1]:
        _render_availability_banner("Parameters", r.parameters_availability, r.parameters_reason)
        if r.parameters_info:
            param_rows = [{
                "Index": p.index,
                "Name": p.name,
                "Type": p.type_spelling,
                "Canonical Type": p.canonical_type or "",
                "Category": p.type_category,
                "Flags": ", ".join(
                    f for f, on in [
                        ("ptr", p.is_pointer), ("lref", p.is_lvalue_reference),
                        ("rref", p.is_rvalue_reference), ("array", p.is_array),
                        ("fn_ptr", p.is_function_pointer), ("const", p.is_const),
                        ("volatile", p.is_volatile), ("restrict", p.is_restrict),
                        ("pointee_const", p.pointee_const),
                    ] if on
                ),
                "Default": p.default_argument if p.has_default_argument else "",
                "Range": _fmt_range(p.source_range),
            } for p in r.parameters_info]
            st.dataframe(param_rows, hide_index=True)
        else:
            st.info("No parameter metadata recorded for this function.")

        rt = r.return_type_info
        if rt is not None:
            _render_availability_banner("Return type", rt.availability, rt.reason)
            st.dataframe(_as_rows({
                "Type": rt.type_spelling or na,
                "Canonical type": rt.canonical_type or na,
                "Category": rt.type_category or na,
                "Pointer": rt.is_pointer,
                "LValue ref": rt.is_lvalue_reference,
                "RValue ref": rt.is_rvalue_reference,
                "Const": rt.is_const,
                "Volatile": rt.is_volatile,
                "Restrict": rt.is_restrict,
            }), hide_index=True)
        else:
            st.info("Return type metadata is unavailable.")

    # 3. Source locations and SHA-256
    with tabs[2]:
        sm = r.source_metadata
        if sm is not None:
            _render_availability_banner("SHA-256", sm.sha256_availability, sm.sha256_reason)
            st.dataframe(_as_rows({
                "File": r.file or na,
                "File SHA-256": sm.file_sha256 or na,
                "Declaration range": _fmt_range(sm.declaration_range),
                "Body range": _fmt_range(sm.body_range),
                "Has body": sm.has_body,
                "Macro expanded": sm.is_macro_expanded,
            }), hide_index=True)
        else:
            st.info("Structured source provenance metadata is unavailable.")

    # 4. Original source-code body
    with tabs[3]:
        sm = r.source_metadata
        if sm is not None:
            _render_availability_banner("Source body", sm.body_availability, sm.body_reason)
            if sm.source_body is not None:
                st.code(sm.source_body, language=_code_language(r.language))
            else:
                st.info("Source body is unavailable for this function.")
        else:
            st.info("Source body metadata is unavailable.")

    # 5. Branches and conditions, including macro provenance and CCN relationship
    with tabs[4]:
        _render_availability_banner("Branch facts", r.branch_facts_availability, r.branch_facts_reason)
        if r.branch_facts:
            branch_rows = [{
                "Fact ID": bf.fact_id,
                "Construct": bf.construct_kind,
                "Condition": bf.condition.text if bf.condition and bf.condition.text else "",
                "Origin": bf.origin.value,
                "Macro": bf.macro_provenance.macro_name if bf.macro_provenance and bf.macro_provenance.is_macro_expanded else "",
                "CCN Status": bf.ccn_status.value,
                "Counts as CCN": bf.counts_as_ccn_decision,
                "Excluded": bf.excluded_from_ccn,
                "Exclusion Reason": bf.exclusion_reason or "",
                "Range": _fmt_range(bf.source_range),
            } for bf in r.branch_facts]
            st.dataframe(branch_rows, hide_index=True)
        else:
            st.info("No branch or condition facts recorded for this function.")

    # 6. Function calls, dispatch and resolution information
    with tabs[5]:
        _render_availability_banner("Call dependencies", r.call_dependencies_availability, r.call_dependencies_reason)
        if r.call_dependencies:
            call_rows = [{
                "Call ID": c.call_id,
                "Callee": c.target.callee_name,
                "Qualified Name": c.target.qualified_name or "",
                "Callee USR": c.target.callee_usr or "",
                "Operation": c.operation_kind.value,
                "Dispatch": c.dispatch_kind.value,
                "Resolution": c.call_resolution_status.value,
                "Target Scope": c.target_scope.value,
                "Definition Presence": c.definition_presence.value,
                "Args": c.argument_count,
                "Range": _fmt_range(c.source_range),
            } for c in r.call_dependencies]
            st.dataframe(call_rows, hide_index=True)
        else:
            st.info("No function call dependencies recorded for this function.")

    # 7. Variable declarations and references
    with tabs[6]:
        _render_availability_banner("Variable dependencies", r.variable_dependencies_availability, r.variable_dependencies_reason)
        if r.variable_dependencies:
            var_rows = [{
                "Dependency ID": vd.dependency_id,
                "Variable": vd.declaration.name,
                "Scope": vd.declaration.scope.value,
                "Type": vd.declaration.type_spelling,
                "Canonical Type": vd.declaration.canonical_type or "",
                "Ownership": vd.declaration.ownership.value,
                "Ref Count": len(vd.references),
                "Usage Kinds": ", ".join(sorted({ref.usage_kind.value for ref in vd.references})),
                "In Condition": any(ref.used_in_condition for ref in vd.references),
                "Decl Range": _fmt_range(vd.declaration.declaration_range),
            } for vd in r.variable_dependencies]
            st.dataframe(var_rows, hide_index=True)
        else:
            st.info("No variable dependencies recorded for this function.")

    # 8. Type dependencies and typedef relationships
    with tabs[7]:
        _render_availability_banner("Type dependencies", r.type_dependencies_availability, r.type_dependencies_reason)
        if r.type_dependencies:
            type_rows = [{
                "Dependency ID": td.dependency_id,
                "Type": td.type_spelling,
                "Canonical Type": td.canonical_type or "",
                "Category": td.type_category,
                "Typedef": td.is_typedef,
                "Underlying Type": td.underlying_type or "",
                "Ownership": td.ownership.value,
                "Template Args": ", ".join(td.template_arguments),
                "Base Classes": ", ".join(td.base_classes),
                "Ref Count": len(td.references),
            } for td in r.type_dependencies]
            st.dataframe(type_rows, hide_index=True)
        else:
            st.info("No type dependencies recorded for this function.")

    # 9. Build-configuration-specific metadata
    with tabs[8]:
        if r.configuration_metadata:
            for cfg_name, cm in sorted(r.configuration_metadata.items()):
                with st.expander(f"Configuration: {cfg_name}", expanded=False):
                    st.dataframe(_as_rows({
                        "Configuration": cm.configuration,
                        "USR": cm.usr or na,
                        "Parameters": len(cm.parameters_info),
                        "Branch facts": len(cm.branch_facts),
                        "Call dependencies": len(cm.call_dependencies),
                        "Variable dependencies": len(cm.variable_dependencies),
                        "Type dependencies": len(cm.type_dependencies),
                        "File SHA-256": cm.source_metadata.file_sha256 if cm.source_metadata and cm.source_metadata.file_sha256 else na,
                    }), hide_index=True)
        else:
            st.info(f"Single or unmerged configuration: {r.configuration or 'default'}")

    # 10. Metadata availability, warnings and limitations
    with tabs[9]:
        sm = r.source_metadata
        avail_rows = [
            {"Category": "USR", "Availability": r.usr_availability.value, "Reason": r.usr_reason or ""},
            {"Category": "Parameters", "Availability": r.parameters_availability.value, "Reason": r.parameters_reason or ""},
            {"Category": "Return Type", "Availability": r.return_type_info.availability.value if r.return_type_info else na,
             "Reason": (r.return_type_info.reason or "") if r.return_type_info else ""},
            {"Category": "Source Body", "Availability": sm.body_availability.value if sm else na,
             "Reason": (sm.body_reason or "") if sm else ""},
            {"Category": "File SHA-256", "Availability": sm.sha256_availability.value if sm else na,
             "Reason": (sm.sha256_reason or "") if sm else ""},
            {"Category": "Branch Facts", "Availability": r.branch_facts_availability.value, "Reason": r.branch_facts_reason or ""},
            {"Category": "Call Dependencies", "Availability": r.call_dependencies_availability.value, "Reason": r.call_dependencies_reason or ""},
            {"Category": "Variable Dependencies", "Availability": r.variable_dependencies_availability.value, "Reason": r.variable_dependencies_reason or ""},
            {"Category": "Type Dependencies", "Availability": r.type_dependencies_availability.value, "Reason": r.type_dependencies_reason or ""},
        ]
        st.dataframe(avail_rows, hide_index=True)
        for w in r.warnings:
            st.warning(w)
        for n in r.notes:
            st.info(n)
        if r.original_data:
            with st.expander("Original row from the imported report"):
                st.write({k: ("" if v is None else v) for k, v in r.original_data.items()})


def _render_warnings(run: AnalysisRun, results: List[FunctionResult]) -> None:
    rows = []
    for f in run.file_results:
        if f.status is not AnalysisStatus.SUCCESS:
            rows.append({"File": f.path, "Function": "(file)",
                         "Type": "File failed" if f.status is AnalysisStatus.FAILED else "File warning",
                         "Message": f.error or "; ".join(f.warnings)})
    for r in results:
        if r.warnings:
            rows.append({"File": r.file or "unavailable", "Function": r.function, "Type": "Function warning",
                         "Message": "; ".join(r.warnings)})
    if rows:
        st.dataframe(rows, hide_index=True)
    else:
        st.success("No analysis warnings were raised. This does not guarantee the results are complete.")


def _render_files(run: AnalysisRun) -> None:
    if run.origin == "source":
        if not run.file_results:
            st.info("No files were analysed.")
            return
        st.dataframe([{"File": f.path, "Language": f.language, "Functions": f.function_count,
                       "Analysis Status": f.status.value, "Build Basis": f.build_basis or "", "Time (s)": round(f.duration_s, 4),
                       "Notes": f.error or "; ".join(f.warnings)} for f in run.file_results], hide_index=True)
    else:
        for k, v in run.details.items():
            if not str(k).startswith("_"):
                st.write(f"**{k}:** {v}")


def _render_skipped(run: AnalysisRun) -> None:
    if run.skipped:
        st.dataframe([{"Item": s.path, "Category": s.category, "Reason": s.reason} for s in run.skipped], hide_index=True)
    else:
        st.info("Nothing was skipped.")


def _render_exports(run: AnalysisRun, cfg: ThresholdConfig, key: str) -> None:
    signature = (id(run), cfg)
    slot = f"{key}_export"
    json_slot = f"{key}_export_json"
    if st.button("Prepare Reports", key=f"{key}_prepare"):
        st.session_state[slot] = (signature, build_workbook(run, cfg), build_csv(run, cfg))
        st.session_state[json_slot] = (signature, build_json(run, cfg))
    ready = st.session_state.get(slot)
    ready_json = st.session_state.get(json_slot)
    if ready and ready[0] == signature:
        stamp = run.created_at.strftime("%Y%m%d_%H%M%S")
        c1, c2, c3 = st.columns(3)
        c1.download_button("Download Excel Report (.xlsx)", ready[1], file_name=f"complexity_report_{stamp}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key=f"{key}_dl_x")
        c2.download_button("Download CSV Report", ready[2], file_name=f"complexity_report_{stamp}.csv",
                           mime="text/csv", key=f"{key}_dl_c")
        if ready_json and ready_json[0] == signature:
            c3.download_button("Download JSON Report (.json)", ready_json[1], file_name=f"complexity_report_{stamp}.json",
                               mime="application/json", key=f"{key}_dl_j")
    elif ready:
        st.info("The threshold or results changed: press 'Prepare Reports' again.")
    else:
        st.caption("Reports use the threshold currently set in the sidebar.")
