"""Internal, operator-controlled settings and read-only presentation helpers."""
from pathlib import Path
import os, csv, json, sqlite3, fcntl
from contextlib import contextmanager, closing
from .paths import ROOT
from .knowledge_admin import initialize
from phase2.cli import load_config
from phase2.common import require, read_json, identity, write_new, confined, ContractError

DEMO_PROJECT = 'INTEGRATION_PILOT_NOT_CLIENT'
DEMO_KNOWLEDGE = 'runs/demo_pilot_browser/313026e150154eaabe4ef717af968c27/knowledge'

def upload_profile(files, root=ROOT, env=None):
    """Only the exact shipped synthetic file can use the explicit demo profile.
    Never infer approvals or apply a reference oracle to arbitrary source.
    """
    env=os.environ if env is None else env
    name=Path(files[0].name).stem if len(files)==1 else 'Uploaded project'
    flags=env.get('AI_TESTING_BUILD_FLAGS','')
    project=env.get('AI_TESTING_PROJECT_NAME','').strip() or name
    kn=env.get('AI_TESTING_KNOWLEDGE_ROOT','').strip()
    explicit=bool(kn or env.get('AI_TESTING_PROJECT_NAME') or flags)
    reference=root/'Phase2/examples/synthetic/bounded_add.c'
    if not explicit and len(files)==1 and Path(files[0].name).name=='bounded_add.c' and reference.is_file() and files[0].getvalue()==reference.read_bytes():
        candidate=root/DEMO_KNOWLEDGE
        if (candidate/'corpus.json').is_file() and (candidate/'oracles.json').is_file():
            return {'project':DEMO_PROJECT,'languages':['C'],'flags':'-std=c11','knowledge':str(candidate),'reference':True}
    return {'project':project,'languages':['C','C++'],'flags':flags,'knowledge':kn or None,'reference':False}

def local_config_path(root=ROOT, env=None):
    env=os.environ if env is None else env
    explicit=env.get('AI_TESTING_MODEL_CONFIG','').strip()
    if explicit:
        p=Path(explicit).expanduser()
        require(p.is_file(),'Configured local model file unavailable; contact the application administrator.')
        return p.resolve()
    for p in (root.parent/'configs/model_config.gpu_8192_fast_demo.json',
              root.parent/'configs/model_config.local.json',root/'models/model_config.local.json'):
        if p.is_file(): return p.resolve()
    raise ContractError('Local model configuration unavailable; run the documented model setup.')

def generation_settings(job, profile, criteria, root=ROOT, env=None):
    """Create only empty per-job knowledge when no approved corpus was configured.
    Respect operator-selected model/knowledge. Never copy or approve quarantine.
    """
    cfg_path=local_config_path(root,env)
    cfg=load_config(cfg_path)
    require(cfg['model'].get('backend')=='llama.cpp','Local llama.cpp configuration required.')
    # Relative model paths in the original config are ambiguous across knowledge roots.
    # Resolve relative paths against the original config directory, never the upload.
    model_path=Path(cfg['model']['gguf_path']).expanduser()
    if not model_path.is_absolute():
        model_path=(cfg_path.parent/model_path).resolve()
        cfg['model']['gguf_path']=str(model_path)
    kn=Path(profile['knowledge']).expanduser().resolve() if profile.get('knowledge') else job/'knowledge'
    if not profile.get('knowledge') and not kn.exists():
        require(cfg['corpus_manifest']=='corpus.json' and cfg['oracle_manifest']=='oracles.json','Administrator must configure the matching knowledge directory.')
        initialize(kn,profile['project'])
    require(kn.is_dir(),'Approved knowledge directory unavailable; contact administrator.')
    for field in ('corpus_manifest','oracle_manifest'):
        manifest=read_json(confined(kn,cfg[field]))
        require(manifest.get('project')==profile['project'],'Configured knowledge belongs to a different project; contact administrator.')
    # Coverage is user-selected, not silently reduced. Fast profile remains operator-controlled.
    from phase2.coverage_intent import normalize_criteria
    cfg['coverage_criteria']=normalize_criteria(criteria)
    require('mcdc' not in cfg['coverage_criteria'] or cfg['max_cases']>=2,'MC/DC needs at least two cases per generation batch.')
    derived=job/'ui_configs'/(identity(cfg)+'.json')
    if derived.exists(): require(read_json(derived)==cfg,'Derived model configuration changed.')
    else: write_new(derived,cfg)
    return kn,derived

@contextmanager
def generation_lock(root=ROOT):
    """One integration generation per installation, across sessions and CLI jobs.
    Kernel releases lock on process exit; no lock-file deletion is needed.
    """
    directory=root/'runs';directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (directory/'.generation_dispatch.lock').open('a+b') as fp:
        try: fcntl.flock(fp,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ContractError('Another generation is already running. Finish it before starting a new run.') from exc
        try: yield
        finally: fcntl.flock(fp,fcntl.LOCK_UN)

def live_progress(job, trial):
    """Read-only provisional progress for this job/trial, never a final verdict."""
    paths=list((job/'generations').glob('*/*_'+trial+'/run.sqlite'))
    if len(paths)!=1:return None
    try:
        with closing(sqlite3.connect(paths[0].resolve().as_uri()+'?mode=ro',uri=True,timeout=.2)) as db:
            # Avoid decoding every saved model response into the UI process.
            completed,candidates=db.execute("""
                SELECT COUNT(*), COALESCE(SUM((SELECT COUNT(*) FROM json_each(r.result,'$.cases')
                    WHERE json_extract(value,'$.superseded_by') IS NULL)),0)
                FROM results r WHERE json_extract(r.result,'$.selection')='selected'
            """).fetchone()
            counts=dict(db.execute("SELECT json_extract(payload,'$.kind'), COUNT(*) FROM events GROUP BY 1").fetchall())
            last=db.execute("SELECT json_extract(payload,'$.data.function_id') FROM events WHERE json_extract(payload,'$.kind')='FUNCTION_STARTED' ORDER BY seq DESC LIMIT 1").fetchone()
        return {'completed':completed,'candidates':candidates,
                'requests':counts.get('GENERATION_STARTED',0),'responses':counts.get('GENERATION_FINISHED',0),
                'failed':counts.get('GENERATION_FAILED',0),'function':last[0] if last else ''}
    except (sqlite3.Error,ValueError,OSError,KeyError,TypeError):return None

def preview_csv(path, limit=200):
    with path.open(encoding='utf-8-sig',newline='') as fp:
        reader=csv.reader(fp); header=next(reader,[])
        from itertools import islice
        rows=list(islice(reader,limit+1))
    return header,rows[:limit],len(rows)>limit

def excel_sheets(path):
    from openpyxl import load_workbook
    book=load_workbook(path,read_only=True,data_only=True)
    try:return list(book.sheetnames)
    finally:book.close()

def preview_excel(path,sheet,limit=200):
    from openpyxl import load_workbook
    from itertools import islice
    book=load_workbook(path,read_only=True,data_only=True)
    try:
        rows=book[sheet].values;header=list(next(rows,()))
        values=list(islice(rows,limit+1))
        return header,[list(r) for r in values[:limit]],len(values)>limit
    finally:book.close()

def function_failures(result):
    """Present actual recorded reasons without treating generation failures as test failures."""
    reasons=list(result.get('reasons',[]))
    for item in result.get('unresolved',[]):
        if isinstance(item,dict) and item.get('reason'):reasons.append(item['reason'])
    for attempt in result.get('attempts',[]):
        if attempt.get('error'):reasons.append(attempt['error'])
        for error in attempt.get('schema_errors',[]):
            if isinstance(error,dict) and error.get('error'):reasons.append(error['error'])
    if result.get('status')=='NO_VALID_CANDIDATES' and not reasons:
        reasons.append('No valid candidates were returned for the requested targets.')
    return list(dict.fromkeys(str(r) for r in reasons if r))
