"""Bounded native TU-reuse experiment, NOT an application worker or generation input.

Runs within one isolated benchmark process; no idle service, IPC, native handle
serialization or cross-job cache. Normal application code keeps its verified replay.
"""
from __future__ import annotations
import os
import resource
import sys
from pathlib import Path
from time import perf_counter
from .paths import P1, verify_job
from .progressive import PREVIEW, assert_replay, targets_for, _verified_inputs
from phase2.common import require, read_json, file_sha, write_new

MAX_UNITS = 16
MAX_DEPENDENCIES = 2048
MAX_DEPENDENCY_BYTES = 128 * 1024 * 1024
MAX_RSS_KIB = 768 * 1024  # Linux ru_maxrss; cooperative check after each native open.


class RetainedUnits:
    def __init__(self):
        self.units = []
        self.dependencies = {}
        self.total_bytes = 0

    def capture(self, result, analyzer):
        require(len(self.units) < MAX_UNITS, 'retained experiment TU limit exceeded')
        require(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss <= MAX_RSS_KIB,
                'retained experiment RSS budget exceeded')
        require(not result.missing_includes and not result.fatal and
                not any(d.severity >= 3 for d in result.diagnostics),
                'retained experiment requires a configured, error-free TU')
        paths = {result.main_file, *(p for p, _ in result.includes)}
        for raw in sorted(paths):
            p = Path(raw).resolve(strict=True)
            require(p.is_file(), 'compiler dependency is not a regular file')
            if p not in self.dependencies:
                require(len(self.dependencies) < MAX_DEPENDENCIES, 'dependency limit exceeded')
                self.total_bytes += p.stat().st_size
                require(self.total_bytes <= MAX_DEPENDENCY_BYTES, 'dependency byte budget exceeded')
                self.dependencies[p] = file_sha(p)
        self.units.append((result, analyzer))

    def verify_dependencies(self):
        for p, expected in self.dependencies.items():
            require(p.is_file() and file_sha(p) == expected, 'retained compiler dependency changed: '+str(p))

    def clear(self):
        self.units.clear()
        self.dependencies.clear()
        self.total_bytes = 0


class ExistingInventory:
    """Read-only adapter to normalize an already analysed project again."""
    def __init__(self, engine):
        self.engine = engine
        self.name, self.version = engine.name, engine.version

    def begin_project(self, selected, all_files, build):
        require(self.engine._ready, 'original compiler inventory not ready')
        require({os.path.realpath(f.disk_path) for f in selected} == set(self.engine._selected),
                'retained project selection changed')
        require({os.path.realpath(f.disk_path) for f in all_files} == set(self.engine._all_real),
                'retained project inputs changed')

    def analyze_file(self, disk_path, display_path, language):
        require(self.engine._ready and os.path.realpath(disk_path) in self.engine._selected,
                'retained inventory cannot parse another file')
        return self.engine.analyze_file(disk_path, display_path, language)


def run_retained(job, inputs, project, languages, flags, top):
    """Generate a benchmark-only enriched preview and return its evidence path."""
    from .analyze import analyze_job
    sys.path.insert(0, str(P1))
    from core.complexity import clang_backend as cb
    from core.complexity.metadata_collector import enrich_unit_metadata
    from models.analysis_result import Language, ThresholdConfig
    from services.project_processor import run_source_analysis
    from services.report_generator import build_json_dict
    retained = RetainedUnits()
    evidence = {}
    started = perf_counter()

    def observe(engine, staged, run, manifest):
        t = perf_counter()
        evidence['preview_seconds'] = t - started
        require(not run.files_failed and not run.errors, 'preview analysis failed')
        require(0 < len(retained.units) <= MAX_UNITS, 'no retained native inventory')
        require({id(unit) for unit, _ in retained.units} == {id(unit) for unit in engine._cache.values()},
                'not every finalized compiler result is retained')
        require(all(not unit.stubbed and not unit.missing_includes for unit, _ in retained.units),
                'experiment excludes recovered or stubbed headers')
        from core.complexity.build_config import UNKNOWN
        require(all(UNKNOWN not in acc.basis for acc in engine._acc.values()),
                'retained experiment requires an explicit build configuration')
        preview = read_json(job/'phase1_export.json')
        require(verify_job(job) == manifest, 'preview changed')
        _verified_inputs(job, manifest)
        retained.verify_dependencies()
        # Every staged file must still match its immutable source snapshot.
        for f in staged.files:
            require(file_sha(f.disk_path) == manifest['files'][f.display_path], 'staged bytes changed')
        rows = sorted((f for f in preview['functions'] if f.get('ccn') is not None), key=lambda f:-f['ccn'])[:top]
        targets = targets_for(rows)
        require(targets, 'no known complexity to enrich')
        by_display = {display: p for p, display in engine._display_of.items()}
        wanted = {(by_display[f], lang, sig) for f, lang, sig in targets}
        enriched = 0
        for unit, analyzer in retained.units:
            enriched += sum((f.file, f.language, f.signature) in wanted for f in unit.functions)
            # Use the same collector, original complete per-TU inventory and macro maps.
            enrich_unit_metadata(unit.functions, analyzer.cursors_by_key, analyzer.project_files,
                tu=analyzer.tu, main_file=unit.main_file, macro_inst=analyzer.macro_inst,
                macro_def_file=analyzer.macro_def_file, metadata_targets=wanted)
            require(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss <= MAX_RSS_KIB,
                    'retained enrichment RSS budget exceeded')
        rerender = run_source_analysis(staged, project_name=project,
            selected_paths=manifest['selected_paths'], selected_languages=[Language(x) for x in languages],
            build_flags=flags, engine=ExistingInventory(engine),
            config_selection=manifest['configuration_selection'], command_assignments=manifest['command_assignments'])
        # Keep this export explicitly non-dispatchable even if metadata happens to be complete.
        rerender.details['metadata_stage'] = PREVIEW
        rerender.details['experimental_retained_tu_not_for_generation'] = True
        result = build_json_dict(rerender, ThresholdConfig(1))
        assert_replay(preview, result)
        retained.verify_dependencies()
        for f in staged.files:
            require(file_sha(f.disk_path) == manifest['files'][f.display_path], 'staged bytes changed during enrichment')
        require(verify_job(job) == manifest, 'preview changed during experiment')
        _verified_inputs(job, manifest)
        path = job/'retained_experiment.json'
        write_new(path, result)
        evidence.update(report=str(path), targets=targets, retained_units=len(retained.units),
                        dependencies=len(retained.dependencies), enriched_raw_functions=enriched,
                        enrichment_seconds=perf_counter()-t)
        retained.clear()

    # Only configured, error-free jobs participate; no speculative target use.
    token = cb._retained_unit_sink.set(retained.capture)
    try:
        manifest = analyze_job(job, inputs, project, languages, 1, flags, fast_display=True,
                               progressive=True, _preview_observer=observe)
        require(evidence.get('report'), 'retained experiment did not produce evidence')
        evidence['combined_seconds'] = perf_counter()-started
        return manifest, evidence
    finally:
        cb._retained_unit_sink.reset(token)
        retained.clear()
