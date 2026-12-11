"""Source-code workflow: upload -> validate -> confirm files -> analyse -> dashboard."""
from __future__ import annotations

import hashlib
from typing import List

import pandas as pd
import streamlit as st

from config import Limits
from core.language_detector import SUPPORTED_LANGUAGES, UPLOAD_EXTENSIONS
from core.complexity import ComplexityEngine, EngineUnavailableError
from models.analysis_result import Language, ThresholdConfig
from services.project_processor import run_source_analysis
from services.source_upload import StagedProject, UploadedItem, stage_uploads
from ui.dashboard import render_run


def _signature(items: List[UploadedItem]) -> str:
    h = hashlib.sha256()
    for it in items:
        h.update(it.name.encode("utf-8", "replace"))
        h.update(bytes(it.data) if not isinstance(it.data, bytes) else it.data)
    return h.hexdigest()


def _drop_staged() -> None:
    staged = st.session_state.pop("src_staged", None)
    if staged is not None:
        staged.cleanup()
    st.session_state.pop("src_sig", None)


ALL_CONFIGS = "All configurations (analysed separately)"


NO_ASSIGNMENT = "(apply to none of them)"


def _configuration_picker(staged: StagedProject, build_flags: str) -> tuple:
    """(config_selection, command_assignments).

    1. compile_commands.json commands whose source matches SEVERAL uploaded files are ambiguous and applied to none - unless the
       tester assigns them to one candidate here.
    2. Files built in several configurations: the tester may pick one; by default all are analysed separately and every result row
       names its configuration (nothing is chosen silently)."""
    import os
    from services.project_processor import make_build_settings
    try:
        first = make_build_settings(staged, build_flags).compile_db
    except Exception:  # noqa: BLE001 - the picker is optional; the analysis reports database problems itself
        return {}, {}
    if first is None:
        return {}, {}
    assignments: dict = {}
    if first.ambiguous:
        st.warning(f"{len(first.ambiguous)} compile_commands.json command(s) match several uploaded files and are NOT applied to any of "
                   f"them unless you assign them below.")
        for shown, cands in first.ambiguous:
            pick = st.selectbox(f"Command for {shown} applies to", [NO_ASSIGNMENT, *cands], key=f"src_assign_{shown}")
            if pick != NO_ASSIGNMENT:
                assignments[shown] = pick
    try:
        db = make_build_settings(staged, build_flags, None, assignments).compile_db if assignments else first
    except Exception:  # noqa: BLE001
        return {}, assignments
    if db.unmatched:
        st.info(f"{len(db.unmatched)} compile_commands.json command(s) match no uploaded file and are not applied (see the analysis notes).")
    display = {os.path.realpath(str(f.disk_path)): f.display_path for f in staged.files}
    multi = {display[r]: db.configs_for(r) for r in db.entries if r in display and len(db.configs_for(r)) > 1}
    chosen: dict = {}
    if not multi:
        return chosen, assignments
    st.markdown("**Compilation configurations** - these files are built in several configurations. Unless you select one, "
                "each configuration is analysed separately.")
    for name in sorted(multi):
        options = {ALL_CONFIGS: ""}
        options.update({f"{c.config_id}  [{c.summary}]  ({sum(e.count for e in c.entries)} command(s))": c.config_id
                        for c in multi[name]})
        pick = st.selectbox(name, list(options), key=f"src_cfg_{name}")
        if options[pick]:
            chosen[name] = options[pick]
    return chosen, assignments


def render(cfg: ThresholdConfig, limits: Limits) -> None:
    st.header("Complexity Analysis")

    try:
        engine = ComplexityEngine()
    except EngineUnavailableError as exc:
        st.error(str(exc))
        return

    c1, c2 = st.columns([2, 3])
    project_name = c1.text_input("Project Name", value="Untitled project", key="src_project").strip() or "Untitled project"
    languages = c2.multiselect("Languages to Analyse", [l.value for l in SUPPORTED_LANGUAGES],
                               default=[l.value for l in SUPPORTED_LANGUAGES], key="src_langs")
    uploads = st.file_uploader("Source Files or ZIP Project", type=UPLOAD_EXTENSIONS,
                               accept_multiple_files=True, key="src_uploader",
                               help="C and C++ source files (.c, .h, .cpp, .cc, .cxx, .hpp, .hh, .hxx) "
                                    "or a ZIP archive of a project; optionally a compile_commands.json. Files are analysed statically and never executed.")

    if not uploads:
        _drop_staged()
        if "src_run" in st.session_state:
            st.divider()
            render_run(st.session_state["src_run"], cfg, "src")
        return

    items = [UploadedItem(u.name, u.getvalue()) for u in uploads]
    sig = _signature(items)
    if st.session_state.get("src_sig") != sig or st.session_state.get("src_staged") is None:
        _drop_staged()
        with st.spinner("Validating upload..."):
            st.session_state["src_staged"] = stage_uploads(items, limits)
        st.session_state["src_sig"] = sig
    if st.session_state.get("src_run_sig") != sig:
        st.session_state.pop("src_run", None)      # results belong to a different upload
    staged: StagedProject = st.session_state["src_staged"]

    for err in staged.errors:
        st.error(err)
    selected_langs = [Language(v) for v in languages]
    candidates = [f for f in staged.files if f.is_selectable(selected_langs)]

    st.subheader("1. Confirm Files")
    st.write(f"Received **{staged.files_received}** file(s): **{len(staged.files)}** supported, "
             f"**{len(staged.skipped)}** skipped.")
    if candidates:
        table = [{"Analyze": True, "File": f.display_path, "Language": (" and ".join(l.value for l in f.header_languages) + " (header)") if len(f.header_languages) > 1 else f.effective_language(selected_langs).value + (" (header, ambiguous)" if f.header_ambiguous else ""),
                  "Size (KB)": round(f.size / 1024, 1), "Notes": "; ".join(f.warnings)} for f in candidates]
        edited = st.data_editor(pd.DataFrame(table), hide_index=True, disabled=["File", "Language", "Size (KB)", "Notes"],
                                key=f"src_select_{sig}_{'-'.join(sorted(languages))}")
        selected_paths = {r["File"] for r in edited.to_dict("records") if r["Analyze"]}
    else:
        selected_paths = set()
        st.warning("No supported source files are available for the selected languages.")
    if staged.skipped:
        with st.expander(f"Skipped files ({len(staged.skipped)})"):
            st.dataframe([{"File": s.path, "Reason": s.reason} for s in staged.skipped], hide_index=True)

    st.subheader("2. Run Analysis")
    with st.expander("Build configuration (optional, recommended)"):
        st.caption("Complexity depends on the build: macros, conditional compilation (#if/#ifdef) and include paths decide "
                   "which code the compiler sees. Upload a **compile_commands.json** together with the sources (in the "
                   "ZIP or as a separate file) for per-file build flags, or type compiler flags below. Without either, "
                   "files are analysed in the default configuration (and explored alternatives) and are never reported "
                   "as the result of the real build.")
        build_flags = st.text_input("Compiler flags for all files", value="", key="src_build_flags",
                                    placeholder="-DUSE_UART=1 -DNDEBUG -Iinclude -std=c++17",
                                    help="Only -D, -U, -I, -isystem, -iquote, -include, -std= and a few -f flags are used.")
        config_selection: dict = {}
        command_assignments: dict = {}
        if staged.compile_dbs:
            st.success("compile_commands.json found in the upload: its flags are used for the files it lists.")
            config_selection, command_assignments = _configuration_picker(staged, build_flags)
    if st.button("Run Analysis", type="primary", disabled=not selected_paths, key="src_run_btn"):
        bar = st.progress(0.0, text="Starting...")

        def on_progress(done: int, total: int, current: str) -> None:
            bar.progress(done / total if total else 1.0, text=f"Analysing {current}" if current else "Finishing...")

        try:
            run = run_source_analysis(staged, project_name=project_name, selected_paths=selected_paths,
                                      selected_languages=selected_langs, engine=engine, progress=on_progress,
                                      build_flags=build_flags, config_selection=config_selection,
                                      command_assignments=command_assignments)
        finally:
            bar.empty()
            _drop_staged()          # uploaded copies are deleted as soon as analysis ends
        st.session_state["src_run"] = run
        st.session_state["src_run_sig"] = sig
        st.rerun()

    if "src_run" in st.session_state:
        st.divider()
        st.subheader("3. Results")
        render_run(st.session_state["src_run"], cfg, "src")
