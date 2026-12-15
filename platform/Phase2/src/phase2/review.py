"""Human release gate for Phase 3 handoff. Hash-bound reviews are not signatures."""
from .common import *
from .store import verify_export


def review_package(run, review):
    obj_keys(review,{"version","run_sha256","reviewer","approval_id","decisions"},{"target_decisions"})
    require(review["version"]=="1.0" and review["run_sha256"]==identity(run),"review bound to different result snapshot")
    string(review["reviewer"],"reviewer",200); string(review["approval_id"],"approval_id",200)
    require(not review["reviewer"].startswith("REPLACE_") and not review["approval_id"].startswith("REPLACE_"),"review template must be completed by authorized reviewer")
    require(run["snapshot"]["model"]["backend"]=="llama.cpp-loopback","fixture/unknown run cannot become Phase 3 deliverable")
    verify_export(run)
    require(run["snapshot"].get("project") != "INTEGRATION_PILOT_NOT_CLIENT", "reference pilot cannot be released as a client handoff")
    cases={c["case_id"]:(r,c) for r in run["results"] for c in r.get("cases",[])}
    seen=set(); accepted=[]; rejected=[]
    for d in review["decisions"]:
        obj_keys(d,{"case_id","candidate_sha256","decision","reason","verified_target_ids"}); cid=d["case_id"]
        require(cid in cases and cid not in seen,"unknown/duplicate reviewed case ID"); seen.add(cid)
        r,c=cases[cid]; require(d["candidate_sha256"]==identity(c),"candidate changed since review")
        string(d["reason"],"review reason",4000)
        require(d["decision"] in {"APPROVE","REJECT","DEFER"},"invalid review decision")
        targets=strings(d["verified_target_ids"],"reviewed targets")
        require(set(targets)<={t for p in [c]+c.get("additional_checked_proposals",[]) for t in p["case"]["target_ids"]},"reviewed target was not proposed")
        if d["decision"]=="APPROVE":
            require(not c.get("superseded_by"),"cannot release superseded prediction")
            require(not r.get("reasons"),"cannot release a function with unresolved source review reasons")
            require(c["expectation_check"]["status"]=="EXPECTATION_VERIFIED","cannot release unverified expectation")
            require(r.get("source_verification",{}).get("status")=="FILE_AND_BODY_BYTES_VERIFIED","cannot release without verified source bytes")
            require(not c["case"]["questions"],"cannot release unresolved question")
            require(not any(a["value"]["kind"]=="unknown" for call in c["case"]["calls"] for a in call["arguments"]),"unknown argument")
            require(not any(s["value"]["kind"]=="unknown" for s in c["case"]["setup"]),"unknown setup")
            accepted.append({"function_id":r["function_id"],"source_snapshot":r["source_snapshot"],"candidate":c,"review":d})
        else: rejected.append(d)
    by_row={}
    for a in accepted:
        fid=a["function_id"]; by_row.setdefault(fid,set()).update(a["review"]["verified_target_ids"])
    rejected_ids={d["case_id"] for d in rejected if d["decision"]=="REJECT"}
    for a in accepted:
        for cid in a["candidate"].get("conflicting_candidate_ids",[]):
            require(cid in rejected_ids,"competing expectation must be explicitly rejected before release")
    closed={}; rows_by_fid={r["function_id"]:r for r in run["results"] if r["selection"]=="selected" and r["function_id"]}
    for d in review.get("target_decisions",[]):
        obj_keys(d,{"function_id","target_id","decision","reason","evidence_ids"})
        fid=d["function_id"]; require(fid in rows_by_fid,"unknown target function")
        rr=rows_by_fid[fid]; require(not rr.get("reasons"),"cannot close targets with unresolved source review reasons")
        require(rr.get("source_verification",{}).get("status")=="FILE_AND_BODY_BYTES_VERIFIED","unverified source for target closure")
        require(d["target_id"] in {t["id"] for t in rr.get("intent_targets",[])},"unknown target")
        require(d["decision"] in {"NOT_APPLICABLE","UNREACHABLE"},"unsupported target disposition")
        string(d["reason"],"target closure rationale",4000)
        allowed={rr["source_snapshot"]["source_id"]}|set(rr.get("applicable_requirement_ids",[]))|{eid for attempt in rr.get("attempts",[]) for eid in attempt.get("supplied_ids",[])}
        ids=strings(d["evidence_ids"],"closure evidence"); require(ids and set(ids)<=allowed,"unknown closure evidence")
        require(d["target_id"] not in closed.setdefault(fid,set()),"duplicate target closure");closed[fid].add(d["target_id"])
    gaps=[]
    scope=run["snapshot"].get("source_scope",{})
    if scope.get("files_failed") or scope.get("errors") or scope.get("skipped") or any(f.get("status") not in {"Successful"} for f in scope.get("file_results",[])):
        gaps.append({"reason":"PHASE1_SOURCE_SCOPE_REVIEW_REQUIRED"})
    for r in run["results"]:
        if r["selection"]=="unclassified": gaps.append({"function_id":r["function_id"],"reason":"UNCLASSIFIED"})
        if r["selection"]!="selected": continue
        target_ids={x["id"] for x in r.get("intent_targets",[])}
        missing=target_ids-by_row.get(r["function_id"],set())-closed.get(r["function_id"],set())
        if not target_ids or missing or r["function_id"] not in by_row or r.get("unresolved"):
            gaps.append({"function_id":r["function_id"],"reason":r["status"],"unreviewed_targets":sorted(missing),"unresolved":r.get("unresolved",[])})
    return {"version":"0.2-interim","run_sha256":identity(run),"review_sha256":identity(review),"reviewer":review["reviewer"],"approval_id":review["approval_id"],"status":"PARTIAL_REVIEWED_HANDOFF" if gaps or len(seen)!=len(cases) or any(d["decision"]=="DEFER" for d in rejected) else "REVIEWED_HANDOFF","approved_cases":accepted,"rejected_or_deferred":rejected,"unreviewed_case_ids":sorted(set(cases)-seen),"function_gaps":gaps,"reviewed_target_dispositions":review.get("target_decisions",[]),"execution_coverage":"NOT_MEASURED_PHASE3"}
