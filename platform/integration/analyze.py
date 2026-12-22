"""Use the Phase 1 performance candidate/serializer. Never build or run uploaded C/C++."""
from __future__ import annotations
from contextlib import ExitStack
from pathlib import Path, PurePosixPath
import shutil
import sys
from time import perf_counter
from .paths import P1, save_new_bytes
from phase2.common import require, write_new, file_sha
import json

DEPENDENCY_DIR_MARKERS = frozenset({'contrib', '3rdparty', 'third_party', 'thirdparty', 'vendor', 'external', 'deps'})
HEADER_SUFFIXES = frozenset({'.h', '.hh', '.hpp', '.hxx', '.h++', '.inl'})
STANDALONE_HEADER_WARNING = 'No uploaded source file includes this header'


def is_dependency_path(display_path: str) -> bool:
    parts = PurePosixPath(display_path).parts[:-1]
    return any(part.lower() in DEPENDENCY_DIR_MARKERS for part in parts)


def is_header_path(display_path: str) -> bool:
    return PurePosixPath(display_path).suffix.lower() in HEADER_SUFFIXES


def _is_real_build_context(configuration: str | None, file_result: dict | None, has_compile_db: bool) -> bool:
    if not has_compile_db:
        return False
    fr = file_result or {}
    warnings = fr.get('warnings') or []
    if any(STANDALONE_HEADER_WARNING in w for w in warnings):
        return False
    cfg = configuration or ''
    configs = fr.get('configurations') or []
    basis = fr.get('build_basis') or ''
    return ('build database' in cfg) or ('build database' in configs) or ('compile_commands.json' in basis)


def build_scope_report(staged_files, requested_paths: set[str], eligible_paths: set[str],
                       export_data: dict, has_compile_db: bool) -> dict:
    file_results = {fr['path']: fr for fr in export_data.get('file_results', []) if fr.get('path')}
    functions = export_data.get('functions', [])

    cpp_defs = [f for f in functions if not is_header_path(f.get('file', '')) and not is_dependency_path(f.get('file', ''))]
    header_defs = [f for f in functions if is_header_path(f.get('file', '')) and not is_dependency_path(f.get('file', ''))]
    dep_defs = [f for f in functions if is_dependency_path(f.get('file', ''))]

    cpp_in_build = sum(1 for f in cpp_defs if _is_real_build_context(f.get('configuration'), file_results.get(f.get('file', '')), has_compile_db))

    header_records = []
    header_in_build = 0
    header_outside = 0
    header_multi_cfg = 0
    for f in header_defs:
        fpath = f.get('file', '')
        fr = file_results.get(fpath, {})
        warnings = fr.get('warnings') or []
        standalone = any(STANDALONE_HEADER_WARNING in w for w in warnings)
        in_build = _is_real_build_context(f.get('configuration'), fr, has_compile_db)
        if in_build:
            header_in_build += 1
            scope_status = 'IN_REAL_BUILD_CONTEXT'
        elif standalone:
            header_outside += 1
            scope_status = 'STANDALONE_HEADER_FALLBACK'
        else:
            header_outside += 1
            scope_status = 'OUTSIDE_BUILD_CONTEXT'
        if ',' in (f.get('configuration') or ''):
            header_multi_cfg += 1
        header_records.append({
            'function_id': f.get('function_id'),
            'file': fpath,
            'function': f.get('function'),
            'configuration': f.get('configuration'),
            'analysis_status': f.get('analysis_status'),
            'in_real_build_context': in_build,
            'scope_status': scope_status,
        })

    standalone_files = sorted({
        fr['path'] for fr in file_results.values()
        if is_header_path(fr['path']) and not is_dependency_path(fr['path'])
        and any(STANDALONE_HEADER_WARNING in w for w in (fr.get('warnings') or []))
    })
    unselected_first_party_headers = sorted(
        p for p in (eligible_paths - requested_paths) if is_header_path(p) and not is_dependency_path(p)
    )
    dep_headers = sorted(
        f.display_path for f in staged_files
        if is_dependency_path(f.display_path) and is_header_path(f.display_path)
    )

    return {
        'has_compile_db': has_compile_db,
        'project_cpp_definitions': {
            'total': len(cpp_defs),
            'in_real_build_context_count': cpp_in_build,
            'outside_build_context_count': len(cpp_defs) - cpp_in_build,
            'files': sorted({f.get('file', '') for f in cpp_defs}),
        },
        'first_party_header_definitions': {
            'total': len(header_defs),
            'analyzed_in_real_build_context_count': header_in_build,
            'outside_analyzed_scope_count': header_outside,
            'standalone_fallback_files': standalone_files,
            'unselected_first_party_headers': unselected_first_party_headers,
            'multi_config_review_count': header_multi_cfg,
            'records': header_records,
        },
        'dependency_only_headers': {
            'total_files': len(dep_headers),
            'excluded_from_selected_scope_count': sum(1 for p in dep_headers if p not in requested_paths),
            'exported_definition_count': len(dep_defs),
            'files': dep_headers,
        },
    }


def analyze_job(job: Path, inputs: list[Path], project: str, languages: list[str],
                threshold: int = 1, flags: str = '', paths: list[str] | None = None,
                configuration_selection: dict|None=None, command_assignments: dict|None=None, *, fast_display: bool=False, progressive: bool=False, metadata_targets=None, _preview_observer=None, _manifest_observer=None) -> dict:
    started=perf_counter(); timings={}
    require(not progressive or (fast_display and metadata_targets is None), 'progressive analysis requires fast display without explicit targets')
    require((_preview_observer is None and _manifest_observer is None) or progressive, "preview observers require progressive mode")
    job = job.resolve(strict=True)
    require(not (job/'analysis_manifest.json').exists() and not (job/'sources').exists(), 'analysis already attempted; create a new job')
    require(bool(project.strip()) and len(project)<=200,'invalid project name')
    require(bool(inputs) and len(inputs)<=1000,'provide 1–1000 local source/ZIP inputs')
    require(languages and set(languages)<={'C','C++'},'select C and/or C++')
    require(type(threshold) is int and threshold>=1,'invalid complexity threshold')
    sys.path.insert(0, str(P1))
    try:
        from config import load_limits
        from services.source_upload import UploadedItem, stage_uploads, sanitize_member_path
        from services.project_processor import run_source_analysis
        from services.report_generator import build_json, build_workbook, build_csv
        from models.analysis_result import Language, ThresholdConfig
    except ImportError as exc:
        raise RuntimeError('Phase 1 dependency unavailable; run setup.sh and doctor') from exc
    with ExitStack() as stack:
        items=[]; limits=load_limits(); replay_inputs=[]
        total=0
        t=perf_counter()
        for p in inputs:
            require(p.is_file() and not p.is_symlink(),'input must be a regular file')
            require(p.stat().st_size<=limits.max_upload_bytes,'input exceeds Phase 1 upload limit')
            if progressive:
                # Preserve exact upload names/order, including compile databases and ZIP
                # structure. Never reconstruct compiler settings from an incomplete export.
                total += p.stat().st_size
                require(total <= limits.max_extracted_bytes, 'combined replay inputs exceed storage limit')
                original=job/'analysis_inputs'/str(len(replay_inputs))/p.name
                original.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                with p.open('rb') as src, original.open('xb') as dst: shutil.copyfileobj(src,dst)
                require(file_sha(original)==file_sha(p), 'input changed while preserving replay bytes')
                replay_inputs.append({'path':original.relative_to(job).as_posix(),'sha256':file_sha(original)})
                p=original
            items.append(UploadedItem(p.name,stack.enter_context(p.open('rb'))))
        timings["preserve_uploads"]=perf_counter()-t
        t=perf_counter(); staged=stage_uploads(items, limits); timings["stage_uploads"]=perf_counter()-t
        try:
            langs=[Language(x) for x in languages]
            eligible={f.display_path for f in staged.files if f.is_selectable(langs)}
            if paths is not None:
                requested=set(paths)
            elif staged.compile_dbs:
                non_dep={p for p in eligible if not is_dependency_path(p)}
                requested=non_dep if non_dep else eligible
            else:
                requested=eligible
            require(requested<=eligible, 'selected path is absent or not eligible')
            require(bool(requested),'no eligible source files; review upload')
            # Independent byte snapshot keyed by exact Phase 1 display path. Staging is temporary.
            t=perf_counter()
            root=job/'sources'; root.mkdir(mode=0o700)
            hashes={}
            for f in staged.files:
                rel=sanitize_member_path(f.display_path)
                require(rel is not None and rel.as_posix()==f.display_path,'unsafe display path')
                dest=root.joinpath(*rel.parts)
                require(dest.resolve().is_relative_to(root.resolve()),'snapshot path escape')
                dest.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                with f.disk_path.open('rb') as src, dest.open('xb') as dst: shutil.copyfileobj(src,dst)
                hashes[f.display_path]=file_sha(dest)
                require(hashes[f.display_path]==file_sha(f.disk_path),'staged bytes changed during snapshot')
            timings["source_snapshot"]=perf_counter()-t
            t=perf_counter()
            extra={}
            if progressive or metadata_targets is not None:
                from core.complexity import ComplexityEngine
                extra['engine']=ComplexityEngine(metadata_targets=() if progressive else metadata_targets)
            run=run_source_analysis(staged,project_name=project,selected_paths=requested,selected_languages=langs,
                       build_flags=flags,config_selection=configuration_selection,command_assignments=command_assignments,**extra)
            timings["phase1_analysis"]=perf_counter()-t
            t=perf_counter(); cfg=ThresholdConfig(threshold)
            if progressive or metadata_targets is not None:
                run.details['metadata_stage']='DEFERRED_PREVIEW' if progressive else 'SELECTIVE_MATERIALIZATION'
                if metadata_targets is not None:
                    run.details['metadata_target_count']=len(metadata_targets)
            export_bytes=build_json(run,cfg)
            save_new_bytes(job/'phase1_export.json', export_bytes)
            scope_report=build_scope_report(staged.files, requested, eligible, json.loads(export_bytes), bool(staged.compile_dbs))
            write_new(job/'build_scope_report.json', scope_report)
            timings['json_export']=perf_counter()-t
            t=perf_counter()
            if not fast_display:
                save_new_bytes(job/'phase1_report.xlsx', build_workbook(run,cfg))
                save_new_bytes(job/'phase1_report.csv', build_csv(run,cfg))
            timings['optional_reports']=perf_counter()-t
            timings['adapter_before_manifest']=perf_counter()-started
            manifest={'version':'1.0','phase1_release':'5.3.0-performance-candidate','status':'ANALYSIS_COMPLETE_REVIEW_SCOPE',
                      'project':project,'files':hashes,'report_sha256':file_sha(job/'phase1_export.json'),
                      'selected_paths':sorted(requested),'languages':languages,'build_flags':flags,
                      'configuration_selection':configuration_selection or {},'command_assignments':command_assignments or {},
                      'source_count':len(hashes),'function_count':len(run.functions),'files_failed':run.files_failed,
                      'errors':run.errors,'metadata_stage':'DEFERRED_PREVIEW' if progressive else 'SELECTIVE_MATERIALIZATION' if metadata_targets is not None else 'FULL',
                      'build_scope_summary':{
                          'has_compile_db':scope_report['has_compile_db'],
                          'project_cpp_definitions':scope_report['project_cpp_definitions']['total'],
                          'project_cpp_in_real_build_context':scope_report['project_cpp_definitions']['in_real_build_context_count'],
                          'first_party_header_definitions':scope_report['first_party_header_definitions']['total'],
                          'first_party_header_in_real_build_context':scope_report['first_party_header_definitions']['analyzed_in_real_build_context_count'],
                          'first_party_header_outside_analyzed_scope':scope_report['first_party_header_definitions']['outside_analyzed_scope_count'],
                          'dependency_only_headers':scope_report['dependency_only_headers']['total_files'],
                          'dependency_only_excluded':scope_report['dependency_only_headers']['excluded_from_selected_scope_count'],
                      },
                      'replay_inputs':replay_inputs,'report_threshold':threshold,'timings_s':{k:round(v,6) for k,v in timings.items()},'fast_display':fast_display}
            if _manifest_observer is not None:
                extras=_manifest_observer(extra['engine'],staged,run,manifest)
                require(set(extras)<={'retained_preview_dependencies_sha256'},'unexpected manifest observer fields')
                manifest.update(extras)
            write_new(job/'analysis_manifest.json',manifest)
            # Retained analysis: the staged workspace is still alive here.
            if _preview_observer is not None:
                _preview_observer(extra['engine'], staged, run, manifest)
            return manifest
        finally:
            staged.cleanup()
