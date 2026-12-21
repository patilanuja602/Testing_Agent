"""Bounded, sequential generation with evidence checks, retry lineage and no silent drops."""
from __future__ import annotations
from . import sequence_contract
from . import multi_tick_constructor
from .common import *
from .context import function_context, make_messages, PROMPT_VERSION
from .knowledge import function_query, applicable
from .contracts import validate_response, stimulus
from copy import deepcopy
from time import perf_counter
from . import __version__
from .model import InferenceTimeout


def run_function(row, export_hash, project, retriever, model, oracles, *, mode="lexical", top_k=5, batch_size=3, attempts=2, max_cases=6, store=None, source_verification=None, coverage_criteria=None, multi_tick_manifest=None):
    base={"row_index":row["row_index"],"function_id":row["function_id"],"selection":row["selection"],"ccn":row["ccn"],"reasons":row["reasons"],"cases":[],"attempts":[],"unresolved":[]}
    if row["selection"]!="selected": return {**base,"status":row["selection"].upper()}
    if source_verification is not None:
        check=source_verification.get(str(row["row_index"]))
        if check is None and row["readiness"]=="ready_for_context":
            return {**base,"status":"SOURCE_REVIEW_REQUIRED","reasons":base["reasons"]+["SOURCE_VERIFICATION_MISSING"]}
        if check is not None:
            base["source_verification"]=check
            if check["status"]!="FILE_AND_BODY_BYTES_VERIFIED": return {**base,"status":"SOURCE_REVIEW_REQUIRED","reasons":base["reasons"]+[check.get("reason","source verification failed")]}
    if row["readiness"]!="ready_for_context": return {**base,"status":"SOURCE_REVIEW_REQUIRED"}
    try: ctx=function_context(row,export_hash,coverage_criteria)
    except ContractError as exc: return {**base,"status":"SOURCE_REVIEW_REQUIRED","reasons":base["reasons"]+[str(exc)]}
    f=ctx["function"]; targets=list(ctx["obligations"]); base["source_snapshot"]=ctx
    if multi_tick_manifest is not None:
        mt_supported, mt_res = multi_tick_constructor.run_multi_tick_if_supported(row["function_id"], multi_tick_manifest)
        if mt_supported:
            return {
                **base,
                "status": "SYSTEM_CONSTRUCTED",
                "origin": "SYSTEM_CONSTRUCTED",
                "multi_tick_status": "EXECUTED",
                "multi_tick": mt_res,
            }
        base["multi_tick_status"] = mt_res["multi_tick_status"]
    sequence_trial = sequence_contract.applies(f)
    if sequence_trial:
        # Exercise each reviewed stimulus independently and retain existing obligations.
        targets = sequence_contract.targets() + targets
        batch_size = 1
        max_cases = min(max_cases, 2)
    warning_review="ANALYSIS_REVIEW_REQUIRED" in row["reasons"]
    if warning_review:
        base["source_readiness"]="PROVISIONAL_COMPILER_WARNING"
        base["unresolved"].append({"reason":"COMPILER_WARNING_REVIEW_REQUIRED","warnings":f.get("warnings",[])})
    mandatory=[c for c in retriever.chunks if c.category=="PROJECT_REQUIREMENT" and applicable(c,f,project)]
    for c in mandatory:
        targets.append({"id":"requirement:"+c.evidence_id,"description":"Evaluate applicable approved requirement: "+c.section,"required_evidence_id":c.evidence_id})
    base["applicable_requirement_ids"]=[c.evidence_id for c in mandatory]
    if not mandatory: base["unresolved"].append({"reason":"NO_APPROVED_PROJECT_REQUIREMENTS"})
    candidates={}; max_prompt=model.context_size-model.max_output-32
    # Keep requirement obligations in separate batches, never competing for a single mandatory passage.
    general=[t for t in targets if "required_evidence_id" not in t]
    batches=[general[i:i+batch_size] for i in range(0,len(general),batch_size)]+[[t] for t in targets if "required_evidence_id" in t]
    abort_after_timeout=False
    for i,batch in enumerate(batches):
        if abort_after_timeout:
            base["unresolved"].append({"batch":i,"reason":"DEFERRED_AFTER_MODEL_TIMEOUT","target_ids":[t["id"] for t in batch]})
            continue
        feedback=[]
        query=function_query(f,"; ".join(t["description"] for t in batch))
        hits=retriever.retrieve(query,f,project,top_k,mode)
        # Preserve omitted evidence IDs and refuse to cut source facts or passages.
        required={t["required_evidence_id"] for t in batch if "required_evidence_id" in t}
        for c in mandatory:
            if c.evidence_id in required and not any(h["evidence"]["evidence_id"]==c.evidence_id for h in hits):
                hits.insert(0,{"evidence":c.packet(),"rank_score":None,"bm25":None,"dense_score":None,"reason":"EXACT_REQUIREMENT_SCOPE"})
        retrieved_ids=[h["evidence"]["evidence_id"] for h in hits]
        # Prefer behavioral requirements over methodology when fitting context.
        hits=sorted(hits,key=lambda h: (h["evidence"]["evidence_id"] not in required,h["evidence"]["category"]!="PROJECT_REQUIREMENT"))
        for a in range(attempts):
            record={}; started=perf_counter(); sent=list(hits); messages=make_messages(ctx,batch,sent,feedback,max_cases,oracles=oracles)
            try:
                prompt_tokens=model.count(messages)
                while prompt_tokens>max_prompt and sent and sent[-1]["evidence"]["evidence_id"] not in required:
                    sent.pop(); messages=make_messages(ctx,batch,sent,feedback,max_cases,oracles=oracles)
                    prompt_tokens=model.count(messages)
                projection = "full"
                if prompt_tokens > max_prompt:
                    messages = make_messages(ctx, batch, sent, feedback, max_cases, oracles=oracles, focused=True)
                    prompt_tokens = model.count(messages)
                    projection = "target_focused"
                if prompt_tokens>max_prompt:
                    # A large set of intent targets may fit as two smaller prompts.
                    # Preserve the complete source snapshot and each mandatory passage.
                    # Split only on the first attempt, with a strictly decreasing size,
                    # so the number of added batches is bounded by the original targets.
                    if a == 0 and len(batch) > 1 and not required:
                        mid = len(batch)//2
                        batches[i+1:i+1] = [batch[:mid],batch[mid:]]
                        split_record={"batch":i,"attempt":a,"status":"SPLIT_CONTEXT_BUDGET","target_ids":[t["id"] for t in batch]}
                        base["attempts"].append(split_record)
                        if store: store.event("TARGET_BATCH_SPLIT",{"row_index":row["row_index"],**split_record})
                    else:
                        base["unresolved"].append({"batch":i,"reason":"CONTEXT_BUDGET_EXCEEDED","target_ids":[t["id"] for t in batch]})
                    break
                ids=[h["evidence"]["evidence_id"] for h in sent]
                record={"batch":i,"attempt":a,"prompt_sha256":identity(messages),"retrieved_ids":retrieved_ids,"supplied_ids":ids,"omitted_ids":[x for x in retrieved_ids if x not in ids],"target_ids":[t["id"] for t in batch],"prompt_tokens":prompt_tokens,"prompt_projection":projection}
                if store: store.event("GENERATION_STARTED",{"row_index":row["row_index"],**record})
                inference_started=perf_counter()
                try: response=model.generate(messages)
                finally: record["inference_seconds"]=round(perf_counter()-inference_started,6)
                record["response"]=response
                if response["finish_reason"]!="stop": raise ContractError("generation incomplete or truncated")
                raw=loads(response["text"]); parsed, errors, questions=validate_response(raw,ctx,batch,sent,max_cases)
                feedback=[e["error"] for e in errors]; record["schema_errors"]=errors; record["unresolved"]=questions; record["target_dispositions"]=raw.get("target_dispositions",[])
                for c in parsed:
                    case=c["case"]; verdict=oracles.check(case,ctx,ids)
                    # A declared requirement target must actually cite its exact passage.
                    target_required={t["required_evidence_id"] for t in batch if t["id"] in case["target_ids"] and "required_evidence_id" in t}
                    if not target_required<=set(case["evidence_ids"]): verdict={"status":"MISSING_REQUIREMENT_CITATION","required_ids":sorted(target_required)}
                    c["expectation_check"]=verdict; c["semantic_review"]="PENDING"; c["attempt_ref"]=[i,a]
                    c["evidence_packet"]=sent
                    if verdict["status"]=="CONTRADICTED" and set(verdict.get("evidence_ids",[]))<=set(ids)&set(case["evidence_ids"]) and case["oracle_class"] in verdict.get("oracle_classes",[]) and not case["questions"]:
                        # Correct only the expectation from independently authored rules. Preserve the
                        # original proposal and re-run the complete structural and oracle checks.
                        fixed=deepcopy(case); fixed["expected"]=deepcopy(verdict["expected"])
                        checked,fix_errors,_=validate_response({"cases":[fixed],"unresolved":[]},ctx,batch,sent,max_cases)
                        if checked and not fix_errors:
                            corrected=checked[0]; corrected_verdict=oracles.check(fixed,ctx,ids)
                            if corrected_verdict["status"]=="EXPECTATION_VERIFIED":
                                corrected.update({"expectation_check":corrected_verdict,"semantic_review":"PENDING","attempt_ref":[i,a],"evidence_packet":sent,"derived_from":c["case_id"],"correction":"INDEPENDENT_ORACLE_EXPECTATION_REPLACEMENT"})
                                c["superseded_by"]=corrected["case_id"]
                                prev=candidates.get(corrected["case_id"])
                                if prev is None: candidates[corrected["case_id"]]=corrected
                                else: prev.setdefault("additional_checked_proposals",[]).append({"case":fixed,"attempt_ref":[i,a],"evidence_packet":sent,"expectation_check":corrected_verdict})
                    if verdict["status"]=="CLASSIFICATION_MISMATCH":
                        allowed=", ".join(verdict.get("oracle_classes",[]))
                        feedback.append(f"{case['title']}: CLASSIFICATION_MISMATCH (got {case['oracle_class']}; permitted oracle_class: {allowed}).")
                    elif verdict["status"]=="UNVERIFIED" and case["oracle_class"]=="CHARACTERIZATION":
                        pass
                    elif verdict["status"]!="EXPECTATION_VERIFIED" and not c.get("superseded_by"):
                        feedback.append(f"{case['title']}: {verdict['status']}. Review evidence; do not invent an expectation.")
                    old=candidates.get(c["case_id"])
                    if old is None or (old["expectation_check"]["status"]!="EXPECTATION_VERIFIED" and verdict["status"]=="EXPECTATION_VERIFIED"):
                        candidates[c["case_id"]]=c
                    elif old["expectation_check"]["status"]==verdict["status"]:
                        # Preserve separately checked proposals at the same expectation status;
                        # do not promote unverified proposals into verified evidence.
                        # Unique stimulus remains one case; target intent is not measured coverage.
                        old.setdefault("additional_checked_proposals",[]).append({"case":case,"attempt_ref":[i,a],"evidence_packet":sent,"expectation_check":verdict})
                    # No union of model-claimed target coverage across distinct generations.
                record["attempt_seconds"]=round(perf_counter()-started,6)
                base["attempts"].append(record)
                if store: store.event("GENERATION_FINISHED",{"row_index":row["row_index"],"batch":i,"attempt":a,"response_sha256":identity(response),"schema_errors":len(errors)})
                # Retries complement earlier valid proposals; do not forget them.
                planned={t for c in candidates.values() if not c.get("superseded_by")
                         for p in [c]+c.get("additional_checked_proposals",[])
                         if p["expectation_check"]["status"] in {"EXPECTATION_VERIFIED","UNVERIFIED","REVIEW_REQUIRED"}
                         for t in p["case"]["target_ids"]}
                missing=[t["id"] for t in batch if t["id"] not in planned and t["id"] not in {d["target_id"] for d in record["target_dispositions"]}]
                if missing: feedback.append("Unaddressed intent targets: "+", ".join(missing))
                for t in batch:
                    if not t.get('requires_pair'): continue
                    # Only a candidate-pair count, not proof of condition independence.
                    # Consider previously accumulated proposals so retries may complement them.
                    proposed = {identity(stimulus(p['case'])) for c in candidates.values()
                                if not c.get('superseded_by') for p in [c]+c.get('additional_checked_proposals',[])
                                if t['id'] in p['case']['target_ids']}
                    if len(proposed)<2 and not any(d['target_id']==t['id'] for d in record['target_dispositions']):
                        feedback.append('Need at least two distinct candidate stimuli for '+t['id']+'; propose independent pairs or report why unavailable.')
                if not feedback and not questions: break
                feedback=(feedback+questions)[:20]
            except ContractError as exc:
                base["attempts"].append({"batch":i,"attempt":a,"error":str(exc),"partial_record":record,"attempt_seconds":round(perf_counter()-started,6)})
                if store: store.event("GENERATION_FAILED",{"row_index":row["row_index"],"batch":i,"attempt":a,"reason":str(exc)})
                if isinstance(exc, InferenceTimeout):
                    # A timed-out request may still occupy the server. Do not
                    # automatically queue another request for this function.
                    base["unresolved"].append({"batch":i,"reason":"MODEL_REQUEST_TIMEOUT","target_ids":[t["id"] for t in batch]})
                    base["dispatch_halted"]="MODEL_REQUEST_TIMEOUT"
                    abort_after_timeout=True
                    break
                feedback=[str(exc)]
    # Multiple expectations for identical stimulus are visible and never silently accepted.
    cases=list(candidates.values()); grouped={}
    for c in cases:
        if not c.get("superseded_by"): grouped.setdefault(identity(stimulus(c["case"])),[]).append(c)
    for group in grouped.values():
        if len({identity(c["case"]["expected"]) for c in group})>1:
            for c in group:
                c["conflicting_candidate_ids"]=[g["case_id"] for g in group if g is not c]
                c["semantic_review"]="CONFLICT_REVIEW_REQUIRED"
    if warning_review:
        for candidate in cases:
            if candidate.get("semantic_review")!="CONFLICT_REVIEW_REQUIRED":
                candidate["semantic_review"]="SOURCE_ANALYSIS_WARNING_REVIEW_REQUIRED"
    base["cases"]=cases; base["intent_targets"]=targets; base["proposed_target_dispositions"]=[d for a in base["attempts"] for d in a.get("target_dispositions",[])]
    for attempt in base["attempts"]:
        if attempt.get("unresolved"):
            base["unresolved"].append({"batch":attempt["batch"],"reason":"MODEL_REPORTED_QUESTIONS","questions":attempt["unresolved"]})
    planned={t for c in cases if not c.get("superseded_by") for p in [c]+c.get("additional_checked_proposals",[]) for t in p["case"]["target_ids"]}
    base["target_accounting"]={"planned_only":sorted(planned),"not_planned":sorted({t["id"] for t in targets}-planned)}
    if coverage_criteria is not None:
        # Count distinct proposed stimuli only; neither outcome nor independent
        # condition influence has been verified by Phase 2.
        mcdc = {}
        for t in targets:
            if not t.get('requires_pair'): continue
            seen = {identity(stimulus(p['case'])) for c in cases if not c.get('superseded_by')
                    for p in [c]+c.get('additional_checked_proposals',[]) if t['id'] in p['case']['target_ids']}
            mcdc[t['id']] = {'distinct_proposed_stimuli':len(seen),'status':'PAIR_REVIEW_REQUIRED' if len(seen)>=2 else 'PAIR_MISSING_OR_INCOMPLETE'}
        base['coverage_design']={'criteria':ctx['coverage_criteria'],'measurement':'NOT_MEASURED_PHASE3','mcdc_pair_candidates':mcdc}
    base["recommended_case_ids"]=[c["case_id"] for c in cases if c["expectation_check"]["status"]=="EXPECTATION_VERIFIED" and not c.get("superseded_by") and c.get("semantic_review")=="PENDING"]
    base["expectation_verified_count"]=sum(c["expectation_check"]["status"]=="EXPECTATION_VERIFIED" for c in cases)
    base["status"]="CANDIDATES_REVIEW_REQUIRED" if cases else "NO_VALID_CANDIDATES"
    return base


def processing_order(rows):
    """Known selected CCNs descending; stable original row index for ties.
    Unknown selected rows are accounted for, then non-selected rows. Never renumber.
    """
    return sorted(rows,key=lambda r:(r['selection']!='selected',r['ccn'] is None,-(r['ccn'] or 0),r['row_index']))


def run_selection(selection,retriever,model,oracles,store,**settings):
    # A timeout does not establish server idleness. Never send the rest of this
    # run to a possibly occupied slot. Export explicit deferred rows instead.
    halted=any(r.get("dispatch_halted")=="MODEL_REQUEST_TIMEOUT" for r in store.results())
    for row in processing_order(selection["rows"]):
        if store.completed(row["row_index"]): continue
        store.event("FUNCTION_STARTED",{"row_index":row["row_index"],"function_id":row["function_id"]})
        try:
            if halted and row["selection"]=="selected" and row["readiness"]=="ready_for_context":
                result={"row_index":row["row_index"],"function_id":row["function_id"],"selection":row["selection"],"ccn":row["ccn"],"status":"DEFERRED_MODEL_TIMEOUT","reasons":["PRIOR_MODEL_REQUEST_TIMEOUT"],"cases":[],"attempts":[],"unresolved":[{"reason":"DEFERRED_AFTER_MODEL_TIMEOUT"}]}
            else:
                result=run_function(row,selection["phase1_export_sha256"],selection["project_name"],retriever,model,oracles,store=store,**settings)
        except ContractError as exc:
            result={"row_index":row["row_index"],"function_id":row["function_id"],"selection":row["selection"],"status":"BLOCKED","reasons":[str(exc)],"cases":[]}
        store.save(row["row_index"],result)
        halted=halted or result.get("dispatch_halted")=="MODEL_REQUEST_TIMEOUT"
    return store.export()
