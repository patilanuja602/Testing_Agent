"""Run the two-phase workflow from a local terminal or from the integrated UI."""
from __future__ import annotations
import argparse
import json
import os
import sys
from pathlib import Path
from .paths import ROOT, P1, P2, create_job, verify_job
from phase2.common import ContractError, write_new, read_json, require
from . import workflow


def main(argv=None):
    os.umask(0o077)
    p=argparse.ArgumentParser(prog='ai-testing',description=__doc__); sub=p.add_subparsers(dest='cmd',required=True)
    def pa(s,name,**kw):s.add_argument(name,type=Path,**kw)
    def selection(s):s.add_argument('--mode',choices=['all','gt','ge','range'],default='all');s.add_argument('--threshold',type=int);s.add_argument('--upper-threshold',type=int)
    def knowledge(s):pa(s,'--knowledge',required=True);pa(s,'--config',required=True)
    a=sub.add_parser('new-job');pa(a,'--runs',default=ROOT/'runs')
    a=sub.add_parser('analyze');pa(a,'job');pa(a,'inputs',nargs='+');a.add_argument('--project',required=True);a.add_argument('--language',choices=['C','C++'],action='append');a.add_argument('--report-threshold',type=int,default=1);a.add_argument('--flags',default='');a.add_argument('--file',action='append');pa(a,'--build-policy');a.add_argument('--fast-display',action='store_true');a.add_argument('--progressive',action='store_true')
    a=sub.add_parser('inspect-function');pa(a,'job');a.add_argument('--row',type=int,required=True);pa(a,'--output',required=True)
    a=sub.add_parser('materialize');pa(a,'job');selection(a)
    a=sub.add_parser('select');pa(a,'job');selection(a);pa(a,'--output')
    a=sub.add_parser('preflight');pa(a,'job');selection(a);knowledge(a);a.add_argument('--exploratory',action='store_true');pa(a,'--output')
    a=sub.add_parser('generate');pa(a,'job');selection(a);knowledge(a);a.add_argument('--exploratory',action='store_true');a.add_argument('--resume',action='store_true');a.add_argument('--trial',default='trial-001');pa(a,'--readiness-output');a.add_argument('--multi-tick-manifest',type=Path,default=None);a.add_argument('--function-id',action='append',default=None)
    a=sub.add_parser('init-knowledge');pa(a,'root');a.add_argument('--project',required=True)
    a=sub.add_parser('draft-document');pa(a,'root');pa(a,'source');a.add_argument('--document-id',required=True);a.add_argument('--authorization',required=True);a.add_argument('--remediation',default='')
    a=sub.add_parser('validate-knowledge');pa(a,'root');pa(a,'--manifest',required=True);pa(a,'--oracles',required=True);pa(a,'--output')
    a=sub.add_parser('compare-retrieval');knowledge(a);pa(a,'--gold',required=True);a.add_argument('--project',required=True);a.add_argument('--k',type=int,default=5);a.add_argument('--modes',nargs='+',choices=['lexical','dense','hybrid'],default=['lexical','dense','hybrid']);pa(a,'--output',required=True)
    a=sub.add_parser('compare-cases');pa(a,'runs',nargs='+');pa(a,'--gold',required=True);pa(a,'--output',required=True);a.add_argument('--target',type=float,default=.95)
    a=sub.add_parser('configure-model');pa(a,'--config',required=True);pa(a,'--output',required=True);pa(a,'--gguf',required=True);a.add_argument('--authorization',required=True);a.add_argument('--expected-sha256');a.add_argument('--context',type=int,default=4096);a.add_argument('--max-output',type=int,default=1200);a.add_argument('--port',type=int,default=8080);a.add_argument('--timeout',type=int,default=600)
    a=sub.add_parser('configure-embedding');pa(a,'--config',required=True);pa(a,'--output',required=True);pa(a,'--model-dir',required=True);a.add_argument('--device',choices=['cpu','cuda'],default='cpu');a.add_argument('--cutoff',type=float,default=0.0);pa(a,'--cache')
    a=sub.add_parser('probe-model');pa(a,'--config',required=True);pa(a,'--output')
    a=sub.add_parser('serve');pa(a,'--config',required=True);pa(a,'--binary',required=True);a.add_argument('--gpu-layers',type=int,default=0);a.add_argument('--threads',type=int,default=4)
    a=sub.add_parser('prepare-pilot');pa(a,'--runs',default=ROOT/'runs');a.add_argument('--authorization',required=True);a.add_argument('--report-threshold',type=int,default=3)
    a=sub.add_parser('doctor');a.add_argument('--require-runtime',action='store_true')
    args=p.parse_args(argv)
    try:
        c=args.cmd
        if c=='new-job': print(create_job(args.runs));return 0
        if c=='analyze':
            from .analyze import analyze_job
            policy=read_json(args.build_policy) if args.build_policy else {}
            require(set(policy)<={'configuration_selection','command_assignments'},'unknown build policy key')
            r=analyze_job(args.job,args.inputs,args.project,args.language or ['C','C++'],args.report_threshold,args.flags,args.file,policy.get('configuration_selection'),policy.get('command_assignments'),fast_display=args.fast_display,progressive=args.progressive)
        elif c=='inspect-function':
            from .progressive import inspect_function
            r=inspect_function(args.job,args.row)
        elif c=='materialize':
            from .progressive import materialize_selection
            r={'report':str(materialize_selection(args.job,args.mode,args.threshold,args.upper_threshold))}
        elif c=='select':r=workflow.select(args.job,args.mode,args.threshold,args.upper_threshold)
        elif c=='preflight':r=workflow.preflight(args.job,args.knowledge,args.config,args.mode,args.threshold,args.upper_threshold,exploratory=args.exploratory)
        elif c=='generate':r={'result_directory':str(workflow.generate(args.job,args.knowledge,args.config,args.mode,args.threshold,args.upper_threshold,exploratory=args.exploratory,resume=args.resume,trial=args.trial,readiness_output=args.readiness_output,multi_tick_manifest=args.multi_tick_manifest,function_id=args.function_id))}
        elif c=='init-knowledge':
            from .knowledge_admin import initialize
            initialize(args.root,args.project);r={'status':'EMPTY_CORPUS_CREATED_NO_INGESTION_APPROVAL','root':str(args.root)}
        elif c=='draft-document':
            from .knowledge_admin import draft_document
            r={'draft':str(draft_document(args.root,args.source,args.document_id,authorization=args.authorization,remediation=args.remediation))}
        elif c=='validate-knowledge':
            from .knowledge_admin import validate_manifest
            r=validate_manifest(args.root,args.manifest,args.oracles)
        elif c=='compare-retrieval':
            from .benchmark import compare_retrieval
            r=compare_retrieval(args.knowledge,args.config,args.gold,args.project,args.k,args.modes)
        elif c=='compare-cases':
            from .benchmark import compare_cases
            r=compare_cases(args.runs,args.gold,args.target)
        elif c=='configure-model':
            from .configure import model_config
            r=model_config(args.config,args.output,args.gguf,args.authorization,args.expected_sha256,args.context,args.max_output,args.port,args.timeout);args.output=None
        elif c=='configure-embedding':
            from .configure import embedding_config
            r=embedding_config(args.config,args.output,args.model_dir,args.device,args.cutoff,args.cache);args.output=None
        elif c=='probe-model':
            from .configure import probe_model
            r=probe_model(args.config)
        elif c=='serve':
            from .model_server import serve
            return serve(args.config,args.binary,args.gpu_layers,args.threads)
        elif c=='prepare-pilot':
            from .pilot import prepare
            r=prepare(args.runs,args.authorization,args.report_threshold)
        elif c=='doctor':
            from .doctor import doctor
            r=doctor();print(json.dumps(r,indent=2));return 2 if args.require_runtime and not r['core_ready'] else 0
        else:raise ContractError('unknown command')
        if getattr(args,'output',None):write_new(args.output,r)
        # Do not dump confidential metadata into command logs by default.
        if c=='inspect-function':r={'status':'INSPECTION_SAVED','output':str(args.output)}
        if c=='select':r={'counts':r['counts'],'policy':r['selection_policy']}
        elif c=='preflight':r={k:r[k] for k in ('state_counts','blockers','model_status','approved_chunk_count')}
        elif c=='analyze':r={k:r[k] for k in ('status','project','function_count','files_failed','source_count','timings_s','build_scope_summary') if k in r}
        print(json.dumps(r,indent=2,ensure_ascii=False));return 0
    except (ContractError,OSError,ValueError,KeyError,TypeError,ImportError,RuntimeError) as e:
        print(f'Blocked: {type(e).__name__}: {str(e)[:500]}',file=sys.stderr);return 2

if __name__=='__main__':raise SystemExit(main())
