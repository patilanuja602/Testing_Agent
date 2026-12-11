#!/usr/bin/env python3
"""Native-only comparative benchmark. Static analysis only; never builds or runs uploads.
Each run is an isolated Python process using the same installed libclang. No mocked timing.
The result is an evidence record, not an independent proof of absolute CCN correctness.
"""
from __future__ import annotations
import argparse, json, os, re, resource, statistics, subprocess, sys, tempfile, zipfile
from pathlib import Path
from time import perf_counter

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from integration.paths import create_job, verify_job
from integration.progressive import core_projection, assert_replay, materialize, targets_for
from phase2.common import require, read_json, write_new, file_sha


def normalize(value):
    # Only random names from the original staging/stub implementations are normalized.
    # All actual type names, source bytes, offsets, configs and evidence are retained.
    if isinstance(value,str):return re.sub(r'(?<=/)(utp_ws_|utp_stubs_)[a-zA-Z0-9_]+(?=/|$)',r'\1<workspace>',value)
    if isinstance(value,list):return [normalize(x) for x in value]
    if isinstance(value,dict):return {k:normalize(v) for k,v in value.items()}
    return value


def worker(args):
    from integration import analyze
    analyze.P1=Path(args.engine).resolve()
    sys.path.insert(0,str(analyze.P1))
    from core.complexity import clang_backend as cb
    # Native API probe; failure is not converted to a zero-function success.
    runtime=cb.ensure_runtime()
    counts={'compiler_opens':0,'ast_inventories':0,'semantic_calls':0,'semantic_functions':0}
    def wrap(module,name,key):
        if not hasattr(module,name):return
        original=getattr(module,name)
        def wrapped(*a,**kw):
            counts[key]+=1;return original(*a,**kw)
        setattr(module,name,wrapped)
    # Baseline uses parse_unit directly; candidate opens through prepare_unit.
    wrap(cb,'prepare_unit' if hasattr(cb,'prepare_unit') else 'parse_unit','compiler_opens')
    wrap(cb.UnitAnalyzer,'run','ast_inventories')
    from core.complexity import metadata_collector as mc
    orig=mc.enrich_unit_metadata
    def count_metadata(functions,*a,**kw):
        counts['semantic_calls']+=1;targets=kw.get('metadata_targets')
        counts['semantic_functions']+=len(functions) if targets is None else sum((f.file,f.language,f.signature) in targets for f in functions)
        return orig(functions,*a,**kw)
    mc.enrich_unit_metadata=count_metadata
    started=perf_counter()
    retained_evidence=None
    if args.variant=='retained':
        from integration.retained_experiment import run_retained
        job=create_job(Path(args.runs))
        m,retained_evidence=run_retained(job,[Path(x) for x in args.inputs],args.project,args.languages,args.flags,args.top)
        path=Path(retained_evidence['report'])
    elif args.variant=='materialize':
        job=Path(args.job);r=read_json(job/'phase1_export.json');known=[f for f in r['functions'] if f.get('ccn') is not None]
        chosen=sorted(known,key=lambda f:-f['ccn'])[:args.top]
        require(chosen,'no known complexity to benchmark enrichment')
        target=targets_for(chosen);path=materialize(job,target);m=verify_job(path.parent)
    else:
        job=create_job(Path(args.runs))
        m=analyze.analyze_job(job,[Path(x) for x in args.inputs],args.project,args.languages,1,args.flags,
                              fast_display=True,progressive=args.variant=='preview')
        path=job/'phase1_export.json'
    r=read_json(path);require(r['files_failed']==0 and r['functions'],'native analysis failed or no function records; inspect report')
    out={'variant':args.variant,'job':str(job),'report':str(path),'libclang':runtime,'seconds_after_probe':perf_counter()-started,
         'functions':len(r['functions']),'known_ccn':sum(f['ccn'] is not None for f in r['functions']),
         'max_rss_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'counts':counts,'stages':m['timings_s']}
    if retained_evidence is not None:out['retained_experiment']=retained_evidence
    print(json.dumps(out));return 0


def run_worker(args,engine,variant,runs,job=None):
    cmd=[sys.executable,str(Path(__file__).resolve()),'--worker','--engine',str(engine),'--variant',variant,
         '--runs',str(runs),'--project',args.project,'--flags='+args.flags,'--top',str(args.top)]
    for l in args.languages:cmd+=['--language',l]
    if job:cmd+=['--job',job]
    cmd+=list(map(str,args.inputs));t=perf_counter()
    proc=subprocess.run(cmd,cwd=ROOT,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},text=True,capture_output=True,timeout=args.timeout)
    require(proc.returncode==0,'native benchmark failed: '+(proc.stderr or proc.stdout)[-3000:])
    r=json.loads(proc.stdout);r['process_wall_s']=perf_counter()-t;return r


def run(args):
    out=args.output.resolve();require(not out.exists(),'benchmark report already exists')
    runs=out.parent/(out.stem+'_runs');runs.mkdir(mode=0o700,parents=True,exist_ok=False)
    baseline=runs/'baseline';baseline.mkdir()
    archive=ROOT/'baseline/Phase1_v5.3.0.zip'
    with zipfile.ZipFile(archive) as z:
        require(z.testzip() is None,'baseline archive corrupted')
        # The package-owned archive is fixed; nevertheless reject escape paths.
        require(all(n.startswith('Phase1/') and '..' not in Path(n).parts for n in z.namelist()),'unexpected baseline archive member')
        z.extractall(baseline)
    for line in (ROOT/'baseline/PHASE1_V5.3.0_SHA256.txt').read_text().splitlines():
        h,p=line.split('  ',1);require(file_sha(baseline/p)==h,'baseline hash mismatch: '+p)
    evidence={'status':'RUNNING','input_sha256':{str(p):file_sha(p) for p in args.inputs},'runs':[],'comparisons':[],
              'notes':['All timings measured on this machine; independent processes, filesystem cache not controlled.',
                       'Native baseline equivalence is not a certification of absolute CCN or generated test accuracy.']}
    try:
        for i in range(args.repeat):
            b=run_worker(args,baseline/'Phase1','baseline',runs)
            evidence['runs'].append(b)
            p=run_worker(args,ROOT/'Phase1','preview',runs)
            evidence['runs'].append(p)
            q=run_worker(args,ROOT/'Phase1','full',runs)
            evidence['runs'].append(q)
            e=run_worker(args,ROOT/'Phase1','materialize',runs,p['job']);evidence['runs'].append(e)
            br,pr,qr,er=[read_json(Path(x['report'])) for x in (b,p,q,e)]
            # Original and candidate MUST agree in per-function and file-level facts.
            assert_replay(normalize(br),normalize(pr));assert_replay(normalize(br),normalize(qr));assert_replay(normalize(br),normalize(er))
            require(all(x['libclang']==b['libclang'] for x in (p,q,e)),'native versions differ')
            require(p['counts']['semantic_functions']==0,'preview performed semantic enrichment')
            require(normalize(br['functions'])==normalize(qr['functions']),'full metadata changed against baseline')
            # Validate selected function metadata, including calls and dependencies;
            # compare all same-signature variants, not merely the first row.
            selected=targets_for(sorted([f for f in pr['functions'] if f['ccn'] is not None],key=lambda f:-f['ccn'])[:args.top])
            wanted=set(selected)
            bf=[f for f in br['functions'] if (f['file'],f['language'],f['signature']) in wanted]
            ef=[f for f in er['functions'] if (f['file'],f['language'],f['signature']) in wanted]
            require(normalize(bf)==normalize(ef),'selected semantic metadata changed against baseline')
            if args.configured_libmodbus:
                require(len(br['functions'])==121 and all(f['ccn'] is not None for f in br['functions']),'configured benchmark does not reproduce audited 121 known CCNs')
                expected={'modbus_reply':76,'_modbus_receive_msg':30,'check_confirmation':38,'send_msg':12,'modbus_mapping_new_start_address':10,'modbus_write_bits':11}
                for name,ccn in expected.items():
                    matches=[f for f in br['functions'] if f['function']==name];require(len(matches)==1 and matches[0]['ccn']==ccn,'audited CCN not reproduced: '+name)
            comparison={'iteration':i+1,'ccn_and_scope':'MATCH','full_metadata':'MATCH','selected_metadata':'MATCH','preview_semantic_visits':0}
            if args.retained_experiment:
                a=run_worker(args,ROOT/'Phase1','retained',runs);evidence['runs'].append(a)
                ar=read_json(Path(a['report']));assert_replay(normalize(br),normalize(ar))
                require(a['libclang']==b['libclang'],'retained native version differs')
                af=[f for f in ar['functions'] if (f['file'],f['language'],f['signature']) in wanted]
                require(normalize(bf)==normalize(af),'retained semantic metadata differs from baseline')
                require(a['counts']['compiler_opens']==p['counts']['compiler_opens'] and a['counts']['ast_inventories']==p['counts']['ast_inventories'],'retained experiment repeated compiler or inventory')
                comparison['retained_metadata']='MATCH'
            evidence['comparisons'].append(comparison)
        evidence['status']='PASS_BASELINE_EQUIVALENCE'
        med={v:statistics.median(x['process_wall_s'] for x in evidence['runs'] if x['variant']==v) for v in ('baseline','preview','full','materialize')}
        if args.retained_experiment:
            med['retained']=statistics.median(x['process_wall_s'] for x in evidence['runs'] if x['variant']=='retained')
        evidence['median_process_wall_s']=med;evidence['preview_speedup']=med['baseline']/med['preview'];evidence['preview_plus_selected_materialization_s']=med['preview']+med['materialize']
    except Exception as exc:
        evidence['status']='FAIL_OR_BLOCKED';evidence['failure']=f'{type(exc).__name__}: {exc}'
    write_new(out,evidence);print(json.dumps({k:v for k,v in evidence.items() if k!='runs'},indent=2));return 0 if evidence['status'].startswith('PASS') else 2


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('inputs',nargs='*',type=Path);p.add_argument('--output',type=Path,default=ROOT/'reports/native_phase1_benchmark.json');p.add_argument('--project',default='libmodbus');p.add_argument('--language',action='append',dest='languages',choices=['C','C++']);p.add_argument('--flags',default='');p.add_argument('--repeat',type=int,default=3);p.add_argument('--top',type=int,default=5);p.add_argument('--timeout',type=int,default=900);p.add_argument('--configured-libmodbus',action='store_true');p.add_argument('--retained-experiment',action='store_true',help='opt-in isolated retained native TU experiment; no application dispatch');p.add_argument('--worker',action='store_true',help=argparse.SUPPRESS);p.add_argument('--variant',choices=['baseline','preview','full','materialize','retained'],default='preview',help=argparse.SUPPRESS);p.add_argument('--engine',default=str(ROOT/'Phase1'),help=argparse.SUPPRESS);p.add_argument('--runs',help=argparse.SUPPRESS);p.add_argument('--job',help=argparse.SUPPRESS)
    args=p.parse_args();args.languages=args.languages or ['C'];require(1<=args.repeat<=20 and 1<=args.top<=1000,'invalid repetition or selection count');require(args.inputs,'provide a source/ZIP input');args.inputs=[x.resolve(strict=True) for x in args.inputs]
    sys.exit(worker(args) if args.worker else run(args))
