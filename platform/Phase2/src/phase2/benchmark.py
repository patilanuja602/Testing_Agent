"""Held-out retrieval and structured-case metrics, with explicit denominators.
No metric here is C/C++ execution success, measured branch coverage, or mutation score.
"""
from __future__ import annotations
from .common import *
from .contracts import stimulus
from math import log2


def retrieval_metrics(retriever, queries, project, mode="lexical", k=5):
    require(isinstance(queries,list) and bool(queries),"empty retrieval gold set")
    rows=[]; seen=set()
    for q in queries:
        obj_keys(q,{"id","query","function","relevant_ids"})
        require(q["id"] not in seen,"duplicate query ID"); seen.add(q["id"])
        expected=set(strings(q["relevant_ids"],"gold relevance",10000)); hits=retriever.retrieve(q["query"],q["function"],project,k,mode)
        ranked=[h["evidence"]["evidence_id"] for h in hits]
        from .knowledge import applicable
        eligible={c.evidence_id for c in retriever.chunks if applicable(c,q["function"],project)}
        require(expected<=eligible,"gold contains unavailable or ineligible evidence")
        hit=[int(x in expected) for x in ranked]; dcg=sum(v/log2(i+2) for i,v in enumerate(hit)); ideal=sum(1/log2(i+2) for i in range(min(k,len(expected))))
        rows.append({"id":q["id"],"ranked":ranked,"answerable":bool(expected),"recall":sum(hit)/len(expected) if expected else None,"reciprocal_rank":next((1/(i+1) for i,v in enumerate(hit) if v),0.0) if expected else None,"ndcg":dcg/ideal if ideal else None,"no_answer_correct":not ranked if not expected else None})
    answerable=[r for r in rows if r["answerable"]]; unanswerable=[r for r in rows if not r["answerable"]]
    def avg(rs,key): return sum(r[key] for r in rs)/len(rs) if rs else None
    return {"mode":mode,"k":k,"query_count":len(rows),"answerable_count":len(answerable),"unanswerable_count":len(unanswerable),"recall_at_k":avg(answerable,"recall"),"mrr_at_k":avg(answerable,"reciprocal_rank"),"ndcg_at_k":avg(answerable,"ndcg"),"no_answer_accuracy":avg(unanswerable,"no_answer_correct"),"rows":rows}


def case_metrics(run,gold):
    """Exact structured stimulus/outcome matching against reviewed independent gold.
    Extra plausible cases are reported as unmatched, not asserted incorrect.
    Missing functions and abstentions count against recall/success.
    """
    obj_keys(gold,{"version","functions"}); require(gold["version"]=="1.0" and gold["functions"],"empty gold functions")
    results={r["function_id"]:r for r in run["results"] if r["selection"]=="selected" and r["function_id"]}
    total=correct=proposed=matched_proposals=wrong=complete=0; rec_total=rec_correct=rec_matched=rec_wrong=rec_complete=0; rows=[]; seen=set()
    for g in gold["functions"]:
        obj_keys(g,{"function_id","function_snapshot_sha256","cases"}); fid=g["function_id"]; require(fid not in seen,"duplicate gold function");seen.add(fid)
        r=results.get(fid,{}); candidates=r.get("cases",[])
        if candidates: require(r["source_snapshot"]["function_snapshot_sha256"]==g["function_snapshot_sha256"],"gold snapshot mismatch")
        require(bool(g["cases"]),"function has no gold cases")
        expected={}
        for c in g["cases"]:
            obj_keys(c,{"setup","calls","expected"}); key=identity(stimulus(c)); require(key not in expected,"duplicate gold stimulus");expected[key]=identity(c["expected"])
        hit=set();bad=0; matched=0; rec_hit=set(); rec_bad=0; rec_m=0; rec_n=0
        for item in candidates:
            c=item["case"];key=identity(stimulus(c));
            recommended=item.get("expectation_check",{}).get("status")=="EXPECTATION_VERIFIED"
            if recommended: rec_n+=1
            if key in expected:
                matched+=1
                if identity(c["expected"])==expected[key]: hit.add(key)
                else: bad+=1
                if recommended:
                    rec_m+=1
                    if identity(c["expected"])==expected[key]:rec_hit.add(key)
                    else:rec_bad+=1
        rec_total+=rec_n;rec_correct+=len(rec_hit);rec_matched+=rec_m;rec_wrong+=rec_bad;rec_complete+=len(rec_hit)==len(expected) and rec_bad==0
        total+=len(expected);correct+=len(hit);proposed+=len(candidates);matched_proposals+=matched;wrong+=bad
        success=len(hit)==len(expected) and bad==0;complete+=success
        rows.append({"function_id":fid,"required_gold_cases":len(expected),"gold_cases_matched":len(hit),"wrong_matched_expectations":bad,"proposals":len(candidates),"complete_on_gold":success})
    return {"gold_function_count":len(seen),"complete_on_gold_functions":complete,"function_success_on_gold":complete/len(seen),"required_gold_cases":total,"correct_gold_cases":correct,"gold_recall":correct/total,"all_proposals_on_gold_functions":proposed,"matched_proposals":matched_proposals,"wrong_matched_expectations":wrong,"matched_expectation_accuracy":(matched_proposals-wrong)/matched_proposals if matched_proposals else None,"unmatched_proposals":proposed-matched_proposals,"oracle_checked_subset":{"proposals":rec_total,"matched":rec_matched,"wrong":rec_wrong,"gold_recall":rec_correct/total,"matched_expectation_accuracy":(rec_matched-rec_wrong)/rec_matched if rec_matched else None,"function_success_on_gold":rec_complete/len(seen),"unmatched":rec_total-rec_matched},"selected_functions_without_gold":sorted(set(results)-seen),"rows":rows,"limitation":"Exact finite gold only; not execution, coverage or semantic equivalence."}
