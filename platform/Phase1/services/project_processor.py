"""Workflow glue: staged files + user selection -> AnalysisRun."""
from __future__ import annotations

from dataclasses import replace
from typing import Collection, List, Optional

from core.analyzer import ProgressCallback, analyze_files
from core.complexity import ComplexityEngine
from models.analysis_result import AnalysisRun, Language, SkippedFile
from core.complexity.build_config import BuildSettings, load_compile_db, user_flags
from services.source_upload import StagedProject


def run_source_analysis(
    staged: StagedProject,
    *,
    project_name: str,
    selected_paths: Collection[str],
    selected_languages: Collection[Language],
    engine: Optional[ComplexityEngine] = None,
    progress: Optional[ProgressCallback] = None,
    build_flags: str = "",
    config_selection: Optional[dict] = None,
    command_assignments: Optional[dict] = None,
) -> AnalysisRun:
    """Analyse the files the user confirmed. Unselected files are reported as skipped."""
    engine = engine or ComplexityEngine()
    to_analyze, not_selected = [], []
    for f in staged.files:
        if f.is_selectable(selected_languages) and f.display_path in selected_paths:
            # An ambiguous header is analysed (and reported) as the language the user selected.
            to_analyze.append(replace(f, language=f.effective_language(selected_languages)))
        else:
            reason = ("Not selected for analysis" if f.is_selectable(selected_languages)
                      else ("Language not selected" if not f.language_basis
                            else f"Language not selected (resolved as {f.language.value}: {f.language_basis})"))
            not_selected.append(SkippedFile(f.display_path, reason, "not_selected"))

    build = make_build_settings(staged, build_flags, config_selection, command_assignments)
    run = analyze_files(
        to_analyze, engine, project_name=project_name,
        selected_languages=list(selected_languages),
        files_uploaded=staged.files_received,
        skipped=list(staged.skipped) + not_selected, progress=progress,
        all_files=staged.files, build=build,
    )
    run.notes.extend(build_notes(build))
    run.errors.extend(staged.errors)
    if not to_analyze:
        run.errors.append("No files were analysed: nothing supported was selected.")
    return run


def make_build_settings(staged: StagedProject, build_flags: str = "", config_selection: Optional[dict] = None,
                        command_assignments: Optional[dict] = None) -> BuildSettings:
    """Build knowledge for this run: compile_commands.json from the upload and/or flags typed by the user."""
    import os
    settings = BuildSettings()
    settings.config_selection = dict(config_selection or {})
    settings.command_assignments = dict(command_assignments or {})
    if build_flags.strip():
        parsed = user_flags(build_flags)
        settings.user_flags = parsed.args
        settings.user_ignored = parsed.ignored + parsed.errors
    if staged.compile_dbs:
        real = {os.path.realpath(str(f.disk_path)): f.display_path for f in staged.files}
        settings.compile_db = load_compile_db(staged.compile_dbs[0], real, assignments=settings.command_assignments)
    return settings


def build_notes(build: BuildSettings) -> List[str]:
    notes: List[str] = []
    if build.compile_db is not None:
        from core.complexity.build_config import COSMETIC_FLAG
        cosmetic = sorted({f for lst in build.compile_db.entries.values() for e in lst for f in e.flags.ignored if COSMETIC_FLAG.match(f)})
        if cosmetic:
            notes.append("compile_commands.json: cosmetic flags ignored (cannot change what the parser sees): " + " ".join(cosmetic[:12]))
        db = build.compile_db
        n_cfg = sum(len(db.configs_for(r)) for r in db.entries)
        multi = sum(1 for r in db.entries if len(db.configs_for(r)) > 1)
        notes.append(f"compile_commands.json: {db.commands_read} command(s) read; {sum(len(v) for v in db.entries.values())} matched to "
                     f"{len(db.entries)} uploaded file(s) in {n_cfg} configuration(s) ({multi} file(s) with several configurations); "
                     f"{db.duplicates_merged} exact duplicate(s) merged; {len(db.ambiguous)} ambiguous and {len(db.unmatched)} unmatched "
                     f"command(s) NOT applied")
        for orig, shown_to in db.assigned[:5]:
            notes.append(f"compile_commands.json: '{orig}' was ASSIGNED by the user to {shown_to} (it was ambiguous between several uploaded files)")
        for orig, cands in db.ambiguous[:5]:
            notes.append(f"compile_commands.json: '{orig}' is ambiguous between {', '.join(cands[:4])}: no flags applied")
        for u in db.unmatched[:5]:
            notes.append(f"compile_commands.json: not applied: {u}")
    if build.user_flags:
        notes.append("Compiler flags used: " + " ".join(build.user_flags))
    if build.user_ignored:
        notes.append("Ignored flags (not relevant to parsing): " + " ".join(build.user_ignored[:12]))
    if build.compile_db is None and not build.user_flags:
        notes.append("No build configuration supplied: files are analysed in the default configuration; files with "
                     "conditional compilation also get explored alternative configurations (not the real build)")
    return notes
