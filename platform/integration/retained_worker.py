"""Opt-in private retained analysis worker. No network listener, no model calls.
Native objects stay in one subprocess. The existing immutable replay cache and
Phase 2 preflight remain the only handoff. Configured clean TUs only.
"""
from __future__ import annotations
import fcntl
import os
import resource
import shutil
import socket
import struct
import subprocess
import sys
from pathlib import Path
from time import monotonic, perf_counter
from .paths import ROOT, P1, verify_job
from .progressive import assert_replay, _verified_inputs, inspect_function, materialize_selection, materialize
from .retained_experiment import RetainedUnits, ExistingInventory, MAX_RSS_KIB
from phase2.common import require, read_json, write_new, file_sha, canonical, loads, confined

MAX_MESSAGE = 1024 * 1024
IDLE_SECONDS = 180
LIFETIME_SECONDS = 900
ANALYZE_TIMEOUT = 900
REQUEST_TIMEOUT = 900

class WorkerUnavailable(RuntimeError):
    """Transport/service unavailable, not an integrity or compiler failure."""


def send(sock, value):
    data = canonical(value)
    require(len(data) <= MAX_MESSAGE, 'worker message too large')
    sock.sendall(struct.pack('!I', len(data)) + data)


def recv(sock):
    def exact(n):
        b = bytearray()
        while len(b) < n:
            chunk = sock.recv(n-len(b))
            if not chunk: raise EOFError('worker pipe closed')
            b.extend(chunk)
        return bytes(b)
    n, = struct.unpack('!I', exact(4))
    require(0 < n <= MAX_MESSAGE, 'invalid worker message length')
    return loads(exact(n))


def verify_dependency_evidence(dest, parent, expected, *, name='retained_dependencies.json'):
    path = dest/name
    require(file_sha(path) == expected, 'retained dependency evidence changed')
    for item in read_json(path):
        require(item['kind'] in ('snapshot','external'),'invalid retained dependency kind')
        p = confined(parent/'sources', item['path']) if item['kind']=='snapshot' else Path(item['path'])
        require(p.is_absolute(),'invalid dependency path')
        require(p.is_file() and file_sha(p)==item['sha256'], 'retained compiler dependency changed: '+str(p))


def dependency_evidence(retained, staged):
    display = {Path(f.disk_path).resolve(): f.display_path for f in staged.files}
    evidence=[]
    for p,h in retained.dependencies.items():
        rel=display.get(p)
        require(rel is not None or not p.is_relative_to(staged.workspace.resolve()), 'untracked temporary compiler dependency')
        evidence.append({'kind':'snapshot' if rel is not None else 'external','path':rel if rel is not None else str(p),'sha256':h})
    return evidence


class RetainedBuilder:
    def __init__(self, job, retained, engine, staged, manifest):
        self.job, self.retained, self.engine, self.staged, self.manifest = job, retained, engine, staged, manifest
        self.preview = read_json(job/'phase1_export.json')
        self.display = {Path(f.disk_path).resolve(): f.display_path for f in staged.files}
        self.evidence = dependency_evidence(retained,staged)
        self.metadata_cache = {}
        self.build_files={Path(p):file_sha(Path(p)) for p in staged.compile_dbs}
        self.check()

    def check(self):
        require(verify_job(self.job)==self.manifest, 'parent preview changed')
        _verified_inputs(self.job,self.manifest)
        self.retained.verify_dependencies()
        verify_dependency_evidence(self.job,self.job,self.manifest['retained_preview_dependencies_sha256'],name='retained_preview_dependencies.json')
        for p,h in self.build_files.items():require(file_sha(p)==h,'retained staged build database changed')
        for f in self.staged.files:
            require(file_sha(f.disk_path)==self.manifest['files'][f.display_path], 'retained staged source changed')
        require(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss <= MAX_RSS_KIB,'retained RSS budget exceeded')

    def __call__(self, dest, inputs, project, languages, threshold, flags, paths, configuration_selection, command_assignments, *, fast_display, metadata_targets):
        from core.complexity.metadata_collector import enrich_unit_metadata
        from models.analysis_result import Language, ThresholdConfig
        from services.project_processor import run_source_analysis
        from services.report_generator import build_json_dict
        t=perf_counter(); self.check()
        wanted={(str(p), lang, sig) for file,lang,sig in metadata_targets for p,display in self.display.items() if display==file}
        require(len(wanted)==len(metadata_targets),'retained target mapping differs')
        # Restore raw metadata after each request; previous inspection must not
        # silently alter the metadata scope or content identity of a later export.
        changed=[]
        try:
            for unit, analyzer in self.retained.units:
                selected=[fn for fn in unit.functions if (fn.file,fn.language,fn.signature) in wanted]
                missing=set()
                for fn in selected:
                    changed.append((fn,fn.metadata))
                    if id(fn) in self.metadata_cache:fn.metadata=self.metadata_cache[id(fn)]
                    else:missing.add((fn.file,fn.language,fn.signature))
                if missing:
                    enrich_unit_metadata(unit.functions,analyzer.cursors_by_key,analyzer.project_files,
                        tu=analyzer.tu,main_file=unit.main_file,macro_inst=analyzer.macro_inst,
                        macro_def_file=analyzer.macro_def_file,metadata_targets=missing)
                    for fn in selected:
                        if fn.metadata is not None:self.metadata_cache[id(fn)]=fn.metadata
            self.check()
            run=run_source_analysis(self.staged,project_name=project,selected_paths=paths,
                selected_languages=[Language(x) for x in languages],build_flags=flags,engine=ExistingInventory(self.engine),
                config_selection=configuration_selection,command_assignments=command_assignments)
            run.details['metadata_stage']='SELECTIVE_MATERIALIZATION'
            run.details['metadata_target_count']=len(metadata_targets)
            report=build_json_dict(run,ThresholdConfig(threshold))
            assert_replay(self.preview,report)
            self.check()
            shutil.copytree(self.job/'sources',dest/'sources')
            write_new(dest/'phase1_export.json',report)
            write_new(dest/'retained_dependencies.json',self.evidence)
            m={**self.manifest,'metadata_stage':'SELECTIVE_MATERIALIZATION','replay_inputs':[],
               'report_sha256':file_sha(dest/'phase1_export.json'),
               'retained_dependencies_sha256':file_sha(dest/'retained_dependencies.json'),
               'timings_s':{'retained_materialization':perf_counter()-t}}
            m.pop('retained_preview_dependencies_sha256',None)
            verify_dependency_evidence(dest,self.job,m['retained_dependencies_sha256'])
            self.check()
            write_new(dest/'analysis_manifest.json',m)
            return m
        finally:
            for fn,previous in changed: fn.metadata=previous


def serve(sock):
    """One job, one inherited socket, at most one worker per installation."""
    sock.settimeout(ANALYZE_TIMEOUT)
    request=recv(sock); job=Path(request['job']).resolve(strict=True)
    require(job.is_relative_to((ROOT/'runs').resolve()), 'worker job must be inside runs')
    lock=(ROOT/'runs'/'.retained-worker.lock').open('a+b')
    try:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            send(sock,{'status':'BUSY'}); return
        sys.path.insert(0,str(P1))
        from core.complexity import clang_backend as cb
        from core.complexity.build_config import UNKNOWN
        from .analyze import analyze_job
        from core.complexity import metadata_collector as mc
        counts={'compiler_opens':0,'ast_inventories':0,'semantic_functions':0}
        def instrument(module,name,key):
            original=getattr(module,name)
            def wrapped(*a,**kw):
                counts[key]+=1;return original(*a,**kw)
            setattr(module,name,wrapped)
        instrument(cb,'prepare_unit','compiler_opens')
        instrument(cb.UnitAnalyzer,'run','ast_inventories')
        original=mc.enrich_unit_metadata
        def counted(functions,*a,**kw):
            targets=kw.get('metadata_targets')
            counts['semantic_functions']+=len(functions) if targets is None else sum((f.file,f.language,f.signature) in targets for f in functions)
            return original(functions,*a,**kw)
        mc.enrich_unit_metadata=counted
        def stats():return {'counts':dict(counts),'max_rss_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
        retained=RetainedUnits(); reason=None
        def capture(unit,analyzer):
            nonlocal reason
            if reason is not None:return
            try: retained.capture(unit,analyzer)
            except (OSError,ValueError,RuntimeError) as exc:
                reason=str(exc);retained.clear()
        def before_manifest(engine,staged,run,manifest):
            nonlocal reason
            try:
                if reason is not None:raise ValueError(reason)
                require(not run.files_failed and not run.errors,'preview analysis failed')
                require(retained.units and {id(u) for u,_ in retained.units}=={id(u) for u in engine._cache.values()},'not every finalized TU retained')
                require(all(not u.stubbed and not u.missing_includes for u,_ in retained.units),'recovered or stubbed headers')
                require(all(UNKNOWN not in acc.basis for acc in engine._acc.values()),'explicit build configuration required')
                entries=dependency_evidence(retained,staged)
            except (OSError,ValueError,RuntimeError) as exc:
                reason=str(exc);retained.clear();return {}
            retained.verify_dependencies()
            path=job/'retained_preview_dependencies.json'
            write_new(path,entries);h=file_sha(path)
            verify_dependency_evidence(job,job,h,name=path.name)
            return {'retained_preview_dependencies_sha256':h}
        def observe(engine,staged,run,manifest):
            if reason is not None:
                send(sock,{'status':'PREVIEW','retained':False,'reason':reason[:1000]});return
            builder=RetainedBuilder(job,retained,engine,staged,manifest)
            send(sock,{'status':'PREVIEW','retained':True,**stats()})
            expiry=monotonic()+LIFETIME_SECONDS
            while monotonic()<expiry:
                sock.settimeout(min(IDLE_SECONDS,max(.001,expiry-monotonic())))
                try: cmd=recv(sock)
                except (EOFError,TimeoutError,ConnectionError):return
                if cmd.get('op')=='close':return
                try:
                    builder.check()
                    path=None
                    if cmd.get('op')=='inspect':
                        # Return only a small acknowledgement; UI reads verified cache through normal CLI.
                        inspect_function(job,cmd['row'],_builder=builder)
                    elif cmd.get('op')=='materialize':
                        path=materialize_selection(job,cmd['mode'],cmd.get('threshold'),cmd.get('upper_threshold'),_builder=builder)
                    elif cmd.get('op')=='targets':
                        path=materialize(job,cmd['targets'],_builder=builder)
                    else:raise ValueError('unknown retained worker operation')
                    send(sock,{'status':'OK','report':str(path) if path else None,**stats()})
                except (OSError,ValueError,RuntimeError) as exc:
                    send(sock,{'status':'ERROR','reason':str(exc)[:2000]});return
        token=cb._retained_unit_sink.set(capture)
        try:
            analyze_job(job,[Path(p) for p in request['inputs']],request['project'],request['languages'],1,
                        request.get('flags',''),request.get('paths'),request.get('configuration_selection'),request.get('command_assignments'),
                        fast_display=True,progressive=True,_preview_observer=observe,_manifest_observer=before_manifest)
        finally:
            cb._retained_unit_sink.reset(token);retained.clear()
    finally:lock.close()


class WorkerClient:
    def __init__(self,process,sock): self.process,self.sock=process,sock
    @classmethod
    def start(cls,request):
        parent,child=socket.socketpair(); job=Path(request['job'])
        try:
            with (job/'retained_worker.log').open('ab') as log:
                process=subprocess.Popen([sys.executable,'-m','integration.retained_worker',str(child.fileno())],cwd=ROOT,
                    pass_fds=(child.fileno(),),stdin=subprocess.DEVNULL,stdout=log,stderr=log,
                    env={**os.environ,'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','PYTHONDONTWRITEBYTECODE':'1'})
        except BaseException: parent.close();raise
        finally:child.close()
        client=cls(process,parent)
        try:
            answer=client.call(request,ANALYZE_TIMEOUT)
            if answer['status']=='BUSY':client.close();return None,answer
            require(answer['status']=='PREVIEW','unexpected worker preview response')
            if not answer['retained']:client.close();return None,answer
            return client,answer
        except BaseException:client.close();raise
    def call(self,request,timeout=REQUEST_TIMEOUT):
        if self.sock is None:raise WorkerUnavailable('retained worker already closed')
        self.sock.settimeout(timeout)
        try:send(self.sock,request);result=recv(self.sock)
        except (OSError,EOFError) as exc:
            self.close();raise WorkerUnavailable('retained worker unavailable; verified replay required') from exc
        if result.get('status')=='ERROR':
            self.close();raise ValueError('Retained analysis blocked: '+result.get('reason','unknown error'))
        return result
    def close(self):
        if self.sock is not None:
            self.sock.close();self.sock=None
        if self.process.poll() is None:
            try:self.process.wait(timeout=.5)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:self.process.kill();self.process.wait()
    def __del__(self):
        try:self.close()
        except Exception:pass


def main():
    os.umask(0o077)
    with socket.socket(fileno=int(sys.argv[1])) as sock:
        try:serve(sock)
        except (OSError,ValueError,RuntimeError,ImportError) as exc:
            try:send(sock,{'status':'ERROR','reason':str(exc)[:2000]})
            except OSError:pass
            return 1
    return 0

if __name__=='__main__':raise SystemExit(main())
