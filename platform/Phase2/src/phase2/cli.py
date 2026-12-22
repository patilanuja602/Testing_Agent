"""Phase 2 command line. Explicit paths, no implicit network or source execution."""
from __future__ import annotations
import argparse
import sys
from pathlib import Path
from .common import *
from . import __version__
from .phase1_ingestion import build_selection, build_selection_from_path, filter_selection_by_function_ids, MAX_BYTES
from .knowledge import load_corpus, Retriever
from .oracles import OracleRegistry
from .model import LocalLlama,FixtureModel
from .store import Store
from .pipeline import run_selection
from .benchmark import retrieval_metrics,case_metrics,generation_audit
from .review import review_package
from .source_verify import verify_selection
from .output import review_template, export_matrix
from .extraction import extract_draft,audit_allowlist
from .preflight import readiness
from .coverage_intent import normalize_criteria
from .dispatch_scope import partition, save_blocked, NoDispatchModel


def code_digest():
    root=Path(__file__).resolve().parent
    return identity([(p.name,file_sha(p)) for p in sorted(root.glob("*.py"))])


def retrieval(root,cfg,project, *, load_dense=True):
    manifest=read_json(confined(root,cfg["corpus_manifest"])); chunks=load_corpus(root,manifest,project=project)
    dense=None
    if load_dense and cfg["retrieval_mode"]!="lexical":
        from .dense import LocalDense
        d=cfg["dense"]; obj_keys(d,{"model_dir","snapshot_sha256","device","min_score"},{"cache_path"})
        # Embedding directory can be separate from the corpus; explicit local path.
        model_dir=Path(d["model_dir"]); model_dir=model_dir if model_dir.is_absolute() else root/model_dir
        dense=LocalDense(model_dir,d["snapshot_sha256"],d["device"],d["min_score"],Path(d["cache_path"]) if d.get("cache_path") else None)
    return Retriever(chunks,dense),manifest


def load_config(path):
    cfg=read_json(path); obj_keys(cfg,{"version","corpus_manifest","oracle_manifest","retrieval_mode","top_k","batch_size","attempts","max_cases","model"},{"dense","coverage_criteria"})
    require(cfg["version"]=="1.0","unsupported config version")
    require(cfg["retrieval_mode"] in {"lexical","dense","hybrid"},"invalid retrieval mode")
    for key,lo,hi in (("top_k",1,20),("batch_size",1,20),("attempts",1,5),("max_cases",1,20)):
        integer(cfg[key],key,lo,hi)
    if "coverage_criteria" in cfg:
        cfg["coverage_criteria"] = normalize_criteria(cfg["coverage_criteria"])
        require("mcdc" not in cfg["coverage_criteria"] or cfg["max_cases"] >= 2, "MC/DC needs at least two cases per generation batch")
    return cfg


def run(args, *, emit_summary=True, project_report=False):
    cfg=load_config(args.config); root=args.root.resolve(strict=True)
    exploratory=getattr(args,"exploratory",False)
    policy=dict(mode=args.mode,threshold=args.threshold,upper_threshold=getattr(args,"upper_threshold",None),allow_warning_candidates=exploratory)
    sel=(build_selection_from_path(args.report, **policy) if project_report else
         build_selection(read_bytes(args.report,MAX_BYTES), **policy))
    sel=filter_selection_by_function_ids(sel,getattr(args,"function_id",None))
    retriever,manifest=retrieval(root,cfg,sel["project_name"])
    oracle_manifest=read_json(confined(root,cfg["oracle_manifest"])); oracles=OracleRegistry(oracle_manifest,sel["project_name"],retriever.chunks)
    source_verification=None
    if not args.fixture:
        require(args.source_root is not None,"real model runs require --source-root for independent source verification")
        source_verification=verify_selection(sel,args.source_root)
    pre=getattr(args,"preflight_report",None)
    eligible,blocked=partition(sel,pre,source_verification,exploratory=exploratory) if pre is not None else (None,[])
    m=cfg["model"]
    if eligible==[] and not args.fixture:
        model=NoDispatchModel()
    elif args.fixture:
        obj_keys(m,{"backend","responses","context_size","max_output"}); require(m["backend"]=="fixture","fixture config required")
        responses=read_json(confined(root,m["responses"])); model=FixtureModel(responses,m["context_size"],m["max_output"])
    else:
        obj_keys(m,{"backend","url","alias","gguf_path","gguf_sha256","context_size","max_output","timeout","seed","operator_attestation"})
        require(m["backend"]=="llama.cpp","local llama.cpp only; use --fixture for synthetic test")
        string(m["operator_attestation"],"model deployment attestation",4000)
        require(not m["operator_attestation"].startswith("REPLACE_"),"complete local model deployment attestation")
        require(not any(d["approval_id"]=="FIXTURE-ONLY" for d in manifest["documents"]),"synthetic fixture approvals are not real runtime approvals")
        require(not any(d["approval_id"]=="FIXTURE-ONLY" for d in oracle_manifest["rules"]),"synthetic fixture oracle approvals are not real runtime approvals")
        model_path=Path(m["gguf_path"]); model_path=model_path if model_path.is_absolute() else root/model_path
        model=LocalLlama(m["url"],m["alias"],model_path,m["gguf_sha256"],m["context_size"],m["max_output"],m["timeout"],m["seed"],max_cases=cfg["max_cases"])
    metadata=sel["phase1_report_metadata"]
    source_scope={"files_failed":metadata.get("files_failed"),"errors":metadata.get("errors",[]),"skipped":metadata.get("skipped",[]),"file_results":[{"path":f.get("path"),"status":f.get("status"),"build_basis":f.get("build_basis")} for f in metadata.get("file_results",[]) if isinstance(f,dict)]}
    snap={"source_scope":source_scope,"source_verification_sha256":identity(source_verification),"version":__version__,"code_sha256":code_digest(),"selection_sha256":identity(sel),"phase1_export_sha256":sel["phase1_export_sha256"],"project":sel["project_name"],"selection_counts":sel["counts"],"selection_policy":sel["selection_policy"],"config_sha256":identity(cfg),"corpus_manifest_sha256":identity(manifest),"oracle_manifest_sha256":identity(oracle_manifest),"approved_evidence_ids":[c.evidence_id for c in retriever.chunks],"model":model.snapshot}
    if "coverage_criteria" in cfg: snap["coverage_criteria"] = cfg["coverage_criteria"]
    require(not args.output.exists(),"output already exists; use a new export path")
    # Fixture streams have positional responses; deliberately no partial-resume claim.
    if args.fixture: require(not args.db.exists(),"fixture runs require a new database")
    with Store(args.db,snap) as store:
        save_blocked(store,blocked)
        result=run_selection(sel,retriever,model,oracles,store,mode=cfg["retrieval_mode"],top_k=cfg["top_k"],batch_size=cfg["batch_size"],attempts=cfg["attempts"],max_cases=cfg["max_cases"],source_verification=source_verification,coverage_criteria=cfg.get("coverage_criteria"),multi_tick_manifest=getattr(args,"multi_tick_manifest",None))
    write_new(args.output,result)
    counts={}
    for r in result["results"]: counts[r["status"]]=counts.get(r["status"],0)+1
    if emit_summary: print(canonical({"status":"CANDIDATE_RUN_COMPLETE_NOT_PRODUCTION_APPROVAL","function_status_counts":counts,"cases":sum(len(r.get("cases",[])) for r in result["results"]),"expectation_verified":sum(r.get("expectation_verified_count",0) for r in result["results"]),"output":str(args.output)}).decode())


def main(argv=None):
    p=argparse.ArgumentParser(prog="phase2",description=__doc__); sub=p.add_subparsers(dest="cmd",required=True)
    def path(parser,name,**kw): parser.add_argument(name,type=Path,**kw)
    s=sub.add_parser("select"); path(s,"report"); s.add_argument("--mode",choices=["all","gt","ge","range"],required=True); s.add_argument("--threshold",type=int); s.add_argument("--upper-threshold",type=int); path(s,"--output",required=True)
    r=sub.add_parser("run"); path(r,"report"); path(r,"--root",required=True); path(r,"--source-root"); path(r,"--config",required=True); path(r,"--db",required=True); path(r,"--output",required=True); r.add_argument("--mode",choices=["all","gt","ge","range"],required=True); r.add_argument("--threshold",type=int); r.add_argument("--upper-threshold",type=int); r.add_argument("--fixture",action="store_true"); r.add_argument("--exploratory",action="store_true"); path(r,"--multi-tick-manifest",default=None); r.add_argument("--function-id",action="append",default=None)
    f=sub.add_parser("preflight"); path(f,"report"); path(f,"--root",required=True); path(f,"--source-root",required=True); path(f,"--config",required=True); path(f,"--output",required=True); f.add_argument("--mode",choices=["all","gt","ge","range"],required=True); f.add_argument("--threshold",type=int); f.add_argument("--upper-threshold",type=int); f.add_argument("--fixture",action="store_true")
    e=sub.add_parser("extract-draft"); path(e,"source"); path(e,"--text",required=True); path(e,"--report",required=True)
    a=sub.add_parser("audit-allowlist"); path(a,"csv"); path(a,"--root",required=True); path(a,"--output",required=True)
    b=sub.add_parser("benchmark-retrieval"); path(b,"--root",required=True); path(b,"--config",required=True); path(b,"--gold",required=True); b.add_argument("--project",required=True); b.add_argument("--k",type=int,default=5); path(b,"--output",required=True)
    c=sub.add_parser("benchmark-cases"); path(c,"run"); path(c,"gold"); path(c,"--output",required=True)
    v=sub.add_parser("review-handoff"); path(v,"run"); path(v,"review"); path(v,"--output",required=True)
    t=sub.add_parser("prepare-review"); path(t,"run"); path(t,"--output",required=True)
    x=sub.add_parser("export-cases"); path(x,"run"); path(x,"--output",required=True)
    h=sub.add_parser("hash"); path(h,"path")
    d=sub.add_parser("hash-model-dir"); path(d,"path")
    args=p.parse_args(argv)
    try:
        if args.cmd=="run": run(args)
        elif args.cmd=="select": write_new(args.output,build_selection(read_bytes(args.report,MAX_BYTES),mode=args.mode,threshold=args.threshold,upper_threshold=getattr(args,"upper_threshold",None)))
        elif args.cmd=="preflight":
            cfg=load_config(args.config); root=args.root.resolve(strict=True)
            sel=build_selection(read_bytes(args.report,MAX_BYTES),mode=args.mode,threshold=args.threshold,upper_threshold=getattr(args,"upper_threshold",None))
            ret,manifest=retrieval(root,cfg,sel["project_name"],load_dense=False)
            om=read_json(confined(root,cfg["oracle_manifest"])); reg=OracleRegistry(om,sel["project_name"],ret.chunks)
            if not args.fixture:
                require(not any(d["approval_id"]=="FIXTURE-ONLY" for d in manifest["documents"]+om["rules"]),"synthetic approvals are not real approvals")
            result=readiness(sel,args.source_root,ret,reg,cfg,fixture=args.fixture)
            write_new(args.output,result)
            print(canonical({"state_counts":result["state_counts"],"blockers":result["blockers"]}).decode())
        elif args.cmd=="extract-draft":
            require(not args.text.exists() and not args.report.exists(),"draft destination exists"); text,report=extract_draft(args.source)
            args.text.parent.mkdir(parents=True,exist_ok=True)
            with args.text.open("xb") as f: f.write(text.encode())
            write_new(args.report,report)
        elif args.cmd=="audit-allowlist": write_new(args.output,audit_allowlist(args.csv,args.root))
        elif args.cmd=="benchmark-retrieval":
            cfg=load_config(args.config); retriever,_=retrieval(args.root,cfg,args.project); write_new(args.output,retrieval_metrics(retriever,read_json(args.gold),args.project,cfg["retrieval_mode"],args.k))
        elif args.cmd=="benchmark-cases":
            run_data,gold=read_json(args.run),read_json(args.gold)
            report=case_metrics(run_data,gold);report["generation_audit"]=generation_audit(run_data,gold)
            write_new(args.output,report)
        elif args.cmd=="review-handoff": write_new(args.output,review_package(read_json(args.run),read_json(args.review)))
        elif args.cmd=="prepare-review": write_new(args.output,review_template(read_json(args.run)))
        elif args.cmd=="export-cases": export_matrix(read_json(args.run),args.output)
        elif args.cmd=="hash": print(file_sha(args.path))
        elif args.cmd=="hash-model-dir":
            root=args.path.resolve(strict=True); require(root.is_dir(),"model directory required"); files=sorted(p for p in root.rglob("*") if p.is_file()); require(all(p.resolve().is_relative_to(root) for p in files),"model symlink escape"); print(identity([(str(p.relative_to(root)),file_sha(p)) for p in files]))
    except (ContractError,OSError,ValueError,KeyError,TypeError,ImportError,RuntimeError) as exc:
        # CLI error should not print full client data or model response.
        print(f"Phase 2 blocked: {type(exc).__name__}: {str(exc)[:500]}",file=sys.stderr); return 2
    return 0

if __name__=="__main__": raise SystemExit(main())
