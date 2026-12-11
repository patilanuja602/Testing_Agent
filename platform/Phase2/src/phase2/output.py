"""Phase 2 candidate exports and explicit non-approved review template.
No execution/coverage report or generated C/C++ is produced here.
"""
from __future__ import annotations
import csv
from .common import *
from .store import verify_export


def review_template(run):
    verify_export(run)
    return {"version":"1.0","run_sha256":identity(run),"reviewer":"REPLACE_WITH_AUTHORIZED_REVIEWER","approval_id":"REPLACE_WITH_APPROVAL_RECORD","decisions":[{"case_id":c["case_id"],"candidate_sha256":identity(c),"decision":"DEFER","reason":"REVIEW_REQUIRED","verified_target_ids":[]} for r in run["results"] for c in r.get("cases",[])],"target_decisions":[]}


def safe_cell(x):
    if isinstance(x,(dict,list)):x=canonical(x).decode()
    if not isinstance(x,str):return x
    return "'"+x if x.lstrip().startswith(('=','+','-','@')) or x.startswith(('\t','\r','\n')) else x


def export_matrix(run,path):
    verify_export(run); path.parent.mkdir(parents=True,exist_ok=True)
    fields=['function_id','configuration','ccn','function_status','case_id','title','scenario_basis','oracle_class','expectation_check','semantic_review','setup','calls','expected','target_ids','evidence_ids','questions','superseded_by','function_reasons','unresolved']
    with path.open('x',encoding='utf-8-sig',newline='') as stream:
        w=csv.DictWriter(stream,fieldnames=fields);w.writeheader()
        for r in run['results']:
            cfg=r.get('source_snapshot',{}).get('function',{}).get('configuration','')
            for c in r.get('cases',[]) or [{}]:
                case=c.get('case',{});row={k:case.get(k,'') for k in fields if k in case}
                row.update({'function_id':r.get('function_id'),'configuration':cfg,'ccn':r.get('ccn'),'function_status':r['status'],'case_id':c.get('case_id',''),'expectation_check':c.get('expectation_check',{}).get('status',''),'semantic_review':c.get('semantic_review',''),'superseded_by':c.get('superseded_by',''),'function_reasons':r.get('reasons',[]),'unresolved':r.get('unresolved',[])})
                w.writerow({k:safe_cell(v) for k,v in row.items()})
