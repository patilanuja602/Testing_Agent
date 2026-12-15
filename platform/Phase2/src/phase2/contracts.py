"""Strict structured output contracts. No model-generated verification flags accepted."""
from .common import *
from copy import deepcopy
BASES = {"EXPLICIT","LOGICAL_INVARIANT","INDUSTRY_EXPECTATION","ASSUMPTION"}
ORACLES = {"SPECIFIED","DERIVED","CHARACTERIZATION","ASSUMPTION","UNKNOWN"}
OBSERVATIONS = {"return","out_parameter","state","dependency_call","error","no_return"}

# Restricted shape for llama.cpp grammar; Python validator below is authoritative.
VALUE_SCHEMA = {"oneOf":[
    {"type":"object","properties":{"kind":{"const":"int"},"value":{"type":"integer"}},"required":["kind","value"],"additionalProperties":False},
    {"type":"object","properties":{"kind":{"const":"bool"},"value":{"type":"boolean"}},"required":["kind","value"],"additionalProperties":False},
    {"type":"object","properties":{"kind":{"enum":["float","text","object_ref","symbol"]},"value":{"type":"string"}},"required":["kind","value"],"additionalProperties":False},
    {"type":"object","properties":{"kind":{"enum":["null","unknown"]},"value":{"type":"null"}},"required":["kind","value"],"additionalProperties":False},
    {"type":"object","properties":{"kind":{"const":"bytes"},"value":{"type":"array","items":{"type":"integer"}}},"required":["kind","value"],"additionalProperties":False}
]}
ARG_SCHEMA = {"type":"object","properties":{"index":{"type":"integer"},"value":VALUE_SCHEMA},"required":["index","value"],"additionalProperties":False}
SETUP_SCHEMA = {"type":"object","properties":{"target":{"type":"string"},"value":VALUE_SCHEMA},"required":["target","value"],"additionalProperties":False}
CALL_SCHEMA = {"type":"object","properties":{"arguments":{"type":"array","items":ARG_SCHEMA}},"required":["arguments"],"additionalProperties":False}
OBS_SCHEMA = {"type":"object","properties":{"step":{"type":"integer"},"kind":{"enum":sorted(OBSERVATIONS)},"target":{"type":"string"},"value":VALUE_SCHEMA},"required":["step","kind","target","value"],"additionalProperties":False}
CASE_SCHEMA = {"type":"object","properties":{"title":{"type":"string"},"scenario_basis":{"enum":sorted(BASES)},"oracle_class":{"enum":sorted(ORACLES)},"target_ids":{"type":"array","items":{"type":"string"}},"evidence_ids":{"type":"array","items":{"type":"string"}},"setup":{"type":"array","items":SETUP_SCHEMA},"calls":{"type":"array","items":CALL_SCHEMA},"expected":{"type":"array","items":OBS_SCHEMA},"questions":{"type":"array","items":{"type":"string"}}},"required":["title","scenario_basis","oracle_class","target_ids","evidence_ids","setup","calls","expected","questions"],"additionalProperties":False}
DISPOSITION_SCHEMA={"type":"object","properties":{"target_id":{"type":"string"},"status":{"enum":["NOT_APPLICABLE_PROPOSED","UNREACHABLE_PROPOSED","INSUFFICIENT_EVIDENCE"]},"reason":{"type":"string"},"evidence_ids":{"type":"array","items":{"type":"string"}}},"required":["target_id","status","reason","evidence_ids"],"additionalProperties":False}
RESPONSE_SCHEMA = {"type":"object","properties":{"cases":{"type":"array","items":CASE_SCHEMA},"unresolved":{"type":"array","items":{"type":"string"}},"target_dispositions":{"type":"array","items":DISPOSITION_SCHEMA}},"required":["cases","unresolved"],"additionalProperties":False}


def response_schema(max_cases=6):
    """Bind the decoder grammar to the same per-request case limit as validation."""
    cap=integer(max_cases,"maximum cases",1,20)
    schema=deepcopy(RESPONSE_SCHEMA)
    schema["properties"]["cases"]["maxItems"]=cap
    return schema


def scoped_response_schema(base, messages):
    """Constrain generated IDs to the supplied batch/evidence, not model guesses.
    Probe requests without a Phase 2 payload keep their original schema.
    Python validation and the independent oracle remain authoritative.
    """
    if len(messages)!=2 or messages[1].get("role")!="user":
        return base
    try:
        payload=loads(messages[1]["content"])
    except (KeyError,TypeError,ContractError):
        return base
    if not isinstance(payload,dict) or "prompt_version" not in payload:
        return base
    targets=strings(payload["current_batch_target_ids"],"batch target IDs",10000)
    evidence=strings(payload["permitted_evidence_ids"],"permitted evidence IDs",10000)
    require(bool(targets) and bool(evidence),"generation schema needs scoped target and evidence IDs")
    scoped=deepcopy(base)
    props=scoped["properties"]
    fields=props["cases"]["items"]["properties"]
    fields["target_ids"].update(items={"enum":targets},minItems=1,maxItems=len(targets))
    fields["evidence_ids"].update(items={"enum":evidence},minItems=1,maxItems=len(evidence))
    dispositions=props["target_dispositions"]
    dispositions["maxItems"]=len(targets)
    dispositions["items"]["properties"]["target_id"]={"enum":targets}
    dispositions["items"]["properties"]["evidence_ids"].update(items={"enum":evidence},maxItems=len(evidence))
    return scoped


def value_check(v):
    obj_keys(v,{"kind","value"}); k,x=v["kind"],v["value"]
    if k=="int": require(type(x) is int and -(1<<127)<=x<(1<<128),"invalid integer value")
    elif k=="bool": require(type(x) is bool,"invalid bool value")
    elif k=="float": require(isinstance(x,str) and len(x)<=100 and __import__('re').fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?",x) is not None,"float must be decimal string")
    elif k in {"null","unknown"}: require(x is None,"null/unknown must be JSON null")
    elif k=="bytes": require(isinstance(x,list) and len(x)<=65536 and all(type(a) is int and 0<=a<=255 for a in x),"invalid bytes")
    elif k in {"text","object_ref","symbol"}: string(x,k,4096)
    else: raise ContractError("unknown typed value kind")


INTEGER_TYPES={"char","signed char","unsigned char","short","short int","unsigned short","unsigned short int","int","signed int","unsigned","unsigned int","long","long int","unsigned long","unsigned long int","long long","long long int","unsigned long long","unsigned long long int","__int128","unsigned __int128"}

def typed_compatibility(v, meta):
    """Coarse type check. ABI ranges/aliasing/object lifetime are NOT established here."""
    if v["kind"]=="unknown": return
    canonical_type=meta.get("canonical_type") or meta.get("type_spelling") or ""
    t=" ".join(w for w in canonical_type.split() if w not in {"const","volatile","restrict"})
    kind=v["kind"]
    if meta.get("is_pointer") or meta.get("is_function_pointer") or meta.get("is_array"):
        require(kind in {"null","object_ref"},"pointer/array requires null or explicit object reference")
    elif meta.get("is_lvalue_reference") or meta.get("is_rvalue_reference"):
        require(kind=="object_ref","reference requires an object reference")
    elif t in {"bool","_Bool"}: require(kind=="bool","boolean value type mismatch")
    elif t in INTEGER_TYPES:
        require(kind=="int","integer value type mismatch")
        if t.startswith("unsigned"): require(v["value"]>=0,"negative unsigned argument is ambiguous conversion")
    elif t in {"float","double","long double"}: require(kind=="float","floating value must be explicit decimal string")
    elif t=="void": raise ContractError("void cannot be a value")


def validate_response(raw, ctx, targets, hits, max_cases=6):
    obj_keys(raw,{"cases","unresolved"},{"target_dispositions"}); strings(raw["unresolved"],"unresolved")
    require(isinstance(raw["cases"],list) and len(raw["cases"])<=max_cases,"invalid case count")
    allowed={x["id"] for x in targets}; evidence={ctx["source_id"]}|{h["evidence"]["evidence_id"] for h in hits}
    dispositions=raw.get("target_dispositions",[]); require(isinstance(dispositions,list) and len(dispositions)<=len(allowed),"invalid target dispositions")
    seen=set()
    for d in dispositions:
        obj_keys(d,DISPOSITION_SCHEMA["required"]); require(isinstance(d["target_id"],str) and d["target_id"] in allowed and d["target_id"] not in seen,"unknown/duplicate disposition target"); seen.add(d["target_id"])
        require(isinstance(d["status"],str) and d["status"] in {"NOT_APPLICABLE_PROPOSED","UNREACHABLE_PROPOSED","INSUFFICIENT_EVIDENCE"},"invalid disposition status")
        string(d["reason"],"disposition reason",2000); require(set(strings(d["evidence_ids"],"disposition evidence"))<=evidence,"invented disposition evidence")
    params=ctx["function"]["parameters_info"]; out=[]; errors=[]
    for i,c in enumerate(raw["cases"]):
        try:
            obj_keys(c,CASE_SCHEMA["required"]); string(c["title"],"title",300)
            require(c["scenario_basis"] in BASES and c["oracle_class"] in ORACLES,"invalid classifications")
            require(bool(strings(c["target_ids"],"target_ids")) and set(c["target_ids"])<=allowed,"unknown or missing target IDs")
            require(bool(strings(c["evidence_ids"],"evidence_ids")) and set(c["evidence_ids"])<=evidence,"invented or missing evidence ID")
            strings(c["questions"],"questions")
            require(isinstance(c["setup"],list) and len(c["setup"])<=64,"invalid setup")
            for s in c["setup"]:
                obj_keys(s,{"target","value"}); string(s["target"],"setup target",300); value_check(s["value"])
            require(isinstance(c["calls"],list) and 1<=len(c["calls"])<=32,"invalid call sequence")
            for call in c["calls"]:
                obj_keys(call,{"arguments"}); args=call["arguments"]
                require(isinstance(args,list) and len(args)==len(params),"argument arity mismatch")
                for j,a in enumerate(args):
                    obj_keys(a,{"index","value"}); require(type(a["index"]) is int and a["index"]==j,"argument index mismatch"); value_check(a["value"])
                    typed_compatibility(a["value"],params[j])
                    require(a["value"]["kind"]!="unknown","unknown argument is not a concrete test stimulus; report an unresolved question instead")
            require(isinstance(c["expected"],list) and len(c["expected"])<=64,"invalid expected outcomes")
            if c["oracle_class"] in {"SPECIFIED","DERIVED"}: require(bool(c["expected"]),"claimed oracle without expectation")
            observed=set()
            for e in c["expected"]:
                obj_keys(e,{"step","kind","target","value"}); integer(e["step"],"step",0,len(c["calls"])-1)
                require(e["kind"] in OBSERVATIONS,"invalid observation kind"); string(e["target"],"observation target",300); value_check(e["value"])
                key=(e["step"],e["kind"],e["target"]); require(key not in observed,"duplicate expected observation"); observed.add(key)
                if e["kind"]=="return":
                    require(ctx["function"]["return_type_info"].get("canonical_type")!="void","return observation invalid for void function")
                    require(e["target"]=="return",'return observation must use target="return"; place coverage target IDs in case.target_ids')
                    typed_compatibility(e["value"],ctx["function"]["return_type_info"])
                if e["kind"]=="out_parameter":
                    require(e["target"].startswith("param:") and e["target"][6:].isdigit(),"out_parameter target must be param:<index>")
                    idx=int(e["target"][6:]); require(idx<len(params) and (params[idx].get("is_pointer") or params[idx].get("is_lvalue_reference") or params[idx].get("is_array")) and not params[idx].get("pointee_const"),"not a writable output parameter")
                    require(c["calls"][e["step"]]["arguments"][idx]["value"]["kind"]!="null","cannot observe an output object through a null argument")
            # ID independent of title/evidence/target labels: duplicate stimulus and expectation are not extra tests.
            case_id="case:"+identity([ctx["function_snapshot_sha256"],c["setup"],c["calls"],c["expected"]])
            out.append({"case_id":case_id,"case":c})
        except (ContractError,TypeError,KeyError) as exc:
            errors.append({"index":i,"error":str(exc)})
    return out,errors,raw["unresolved"]


def stimulus(c):
    return {"setup":c["setup"],"calls":c["calls"]}
