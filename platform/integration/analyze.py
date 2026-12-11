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
            requested=set(paths) if paths is not None else eligible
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
            save_new_bytes(job/'phase1_export.json', build_json(run,cfg))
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
                      'errors':run.errors,'metadata_stage':'DEFERRED_PREVIEW' if progressive else 'SELECTIVE_MATERIALIZATION' if metadata_targets is not None else 'FULL','replay_inputs':replay_inputs,'report_threshold':threshold,'timings_s':{k:round(v,6) for k,v in timings.items()},'fast_display':fast_display}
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
