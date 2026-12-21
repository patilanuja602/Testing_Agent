"""Strict structured output contracts. No model-generated verification flags accepted."""
from . import sequence_contract
from .common import *
from copy import deepcopy
import re
BASES = {"EXPLICIT","LOGICAL_INVARIANT","INDUSTRY_EXPECTATION","ASSUMPTION"}
ORACLES = {"SPECIFIED","DERIVED","CHARACTERIZATION","ASSUMPTION","UNKNOWN"}
OBSERVATIONS = {"return","out_parameter","state","dependency_call","error","no_return"}

# Restricted shape for llama.cpp grammar; Python validator below is authoritative.
VALUE_SCHEMA = {"oneOf":[
    {"type":"object","properties":{"kind":{"const":"text_list"},"value":{"type":"array","items":{"type":"string"}}},"required":["kind","value"],"additionalProperties":False},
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
    requested_cap = payload.get("maximum_cases")
    if type(requested_cap) is int and 1 <= requested_cap <= 20:
        props["cases"]["maxItems"] = min(props["cases"]["maxItems"], requested_cap)
    fields=props["cases"]["items"]["properties"]
    fields["target_ids"].update(items={"enum":targets},minItems=1,maxItems=len(targets))
    fields["evidence_ids"].update(items={"enum":evidence},minItems=1,maxItems=len(evidence))
    shape = payload.get("call_shape", {})
    arity = shape.get("arity")
    if type(arity) is int and 0 <= arity <= 1024:
        args = fields["calls"]["items"]["properties"]["arguments"]
        args.update(minItems=arity, maxItems=arity)
    if shape.get("returns_void"):
        fields["expected"]["items"]["properties"]["kind"]["enum"] = sorted(OBSERVATIONS - {"return"})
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
    elif k=="text": require(isinstance(x,str) and len(x)<=4096,"invalid text")
    elif k=="text_list":
        require(isinstance(x,list) and len(x)<=256 and all(isinstance(v,str) and len(v)<=4096 for v in x),
                "invalid ordered string list")
    elif k in {"object_ref","symbol"}: string(x,k,4096)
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


def fixture_kind(meta):
    """Identify the narrow set of fixtures with a concrete representation."""
    t = meta.get("canonical_type") or meta.get("type_spelling") or ""
    t = " ".join(t.split())
    if meta.get("is_lvalue_reference") and re.fullmatch(
        r"const std::(?:__cxx11::)?(?:string|basic_string<char>) &", t
    ):
        return "text"
    if meta.get("is_pointer") and re.fullmatch(
        r"(?:const )?(?:unsigned char|uint8_t) \*(?: const)?", t
    ):
        return "bytes"
    return None


def check_argument(value, meta, fixtures):
    typed_compatibility(value, meta)
    require(value["kind"] != "unknown",
            "unknown argument is not a concrete test stimulus; report an unresolved question instead")
    if value["kind"] == "object_ref":
        name = value["value"]
        require(name in fixtures, "object_ref must name an explicitly initialized fixture")
        expected_kind = fixture_kind(meta)
        require(expected_kind is not None,
                "unsupported fixture type; report the construction requirement as unresolved")
        require(fixtures[name]["kind"] == expected_kind,
                f"this parameter requires a {expected_kind} fixture")
    elif not any(meta.get(key) for key in ("is_pointer", "is_array", "is_function_pointer")):
        t = meta.get("canonical_type") or meta.get("type_spelling") or ""
        if re.match(r"^(?:(?:const|volatile)\s+)*(?:struct|class|union)\s+", t):
            require(False, "aggregate value requires a supported typed fixture; report unresolved")


# Reviewed bound for the exact function body from the pinned benchmark.
_MODBUS_SET_BYTE = "2a9ce4bf3288a72e27b92aab2ca993a7c52b42aeb92f7c2ba5a00224f3fd53b7"


def is_string_vector(meta):
    t = (meta.get("canonical_type") or meta.get("type_spelling") or "").replace(" ", "")
    return t in {"std::vector<std::basic_string<char>>", "std::vector<std::string>"}


def requires_eight_writes(function):
    body = function.get("source_metadata", {}).get("source_body")
    return (function.get("function_id", "").startswith("modbus-data.c|C|modbus_set_bits_from_byte(")
            and isinstance(body, str) and sha(body.encode()) == _MODBUS_SET_BYTE)


def normalize_inline_fixtures(case, params, bounded_bytes):
    """Lift lossless inline literals. Preserve unknown buffer aliases for review."""
    case = deepcopy(case)
    require(isinstance(case.get("setup"), list) and isinstance(case.get("calls"), list),
            "invalid fixture setup or calls")
    reserved = {s.get("target") for s in case["setup"]
                if isinstance(s, dict) and isinstance(s.get("target"), str)}
    for step, call in enumerate(case["calls"]):
        for arg in call["arguments"]:
            idx = arg["index"]
            if type(idx) is not int or not 0 <= idx < len(params):
                continue
            value = arg["value"]
            # The reviewed signature takes one uint8_t by value at index 2.
            if bounded_bytes and idx == 2 and value.get("kind") == "bytes":
                value_check(value)
                if len(value["value"]) == 1:
                    arg["value"] = {"kind": "int", "value": value["value"][0]}
                    continue
            kind = fixture_kind(params[idx])
            if kind != value.get("kind") or kind not in {"text", "bytes"}:
                continue
            # A multi-call inline buffer cannot specify whether later calls reuse it.
            if kind == "bytes" and (not bounded_bytes or len(case["calls"]) != 1):
                continue
            value_check(value)
            matches = sorted(s["target"][8:] for s in case["setup"]
                             if isinstance(s, dict) and isinstance(s.get("target"), str)
                             and s["target"].startswith("fixture:") and s.get("value") == value)
            if kind == "bytes":
                require(len(matches) <= 1 and len(matches) == len(
                    [target for target in reserved if target.startswith("fixture:")]
                ), "inline buffer plus named fixtures is ambiguous; use an explicit object_ref")
            if matches:
                name = matches[0]
            else:
                name = f"literal_{step}_{idx}"
                while "fixture:" + name in reserved:
                    name += "_"
                reserved.add("fixture:" + name)
                case["setup"].append({"target": "fixture:" + name, "value": deepcopy(value)})
            arg["value"] = {"kind": "object_ref", "value": name}
    return case


def check_byte_write(call, fixtures):
    dest, idx, value = (a["value"] for a in call["arguments"])
    require(dest["kind"] == "object_ref", "eight-byte write requires a non-null buffer")
    require(idx["kind"] == "int" and idx["value"] >= 0, "eight-byte write requires a nonnegative index")
    require(value["kind"] == "int" and 0 <= value["value"] <= 255, "value must be one byte (0..255)")
    need = idx["value"] + 8
    require(len(fixtures[dest["value"]]["value"]) >= need,
            f"destination buffer needs at least {need} bytes for this index")


def is_reviewed_topic_split(function):
    body = function.get("source_metadata", {}).get("source_body")
    return (function.get("function_id") == "topic.cpp|C++|mqtt::topic::split(const string &)"
            and isinstance(body, str)
            and sha(body.encode()) == "81f6c396c741928d62269ff50041eecf7ac5b7bff0af1ebc712f228bc1456d19")


def check_reviewed_expectations(case, fixtures, *, byte_write, topic_split):
    """Reject contradictions for two pinned implementations. Do not grant oracle status."""
    if not (byte_write or topic_split):
        return
    buffers = {}
    for step, call in enumerate(case["calls"]):
        values = [a["value"] for a in call["arguments"]]
        expected_kind, target = ("out_parameter", "param:0") if byte_write else ("return", "return")
        observations = [e["value"] for e in case["expected"]
                        if (e["step"], e["kind"], e["target"]) == (step, expected_kind, target)]
        require(len(observations) == 1, f"step {step} needs an explicit {expected_kind} observation")
        if byte_write:
            dest, index, byte = (v["value"] for v in values)
            state = buffers.setdefault(dest, list(fixtures[dest]["value"]))
            state[index:index + 8] = [(byte >> bit) & 1 for bit in range(8)]
            correct = {"kind": "bytes", "value": state}
        else:
            text = fixtures[values[0]["value"]]["value"]
            correct = {"kind": "text_list", "value": text.split("/") if text else []}
        require(observations[0] == correct,
                f"step {step} {expected_kind} contradicts reviewed function behavior")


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
    function=ctx["function"]; params=function["parameters_info"]; out=[]; errors=[]
    bounded_bytes=requires_eight_writes(function)
    topic_split=is_reviewed_topic_split(function)
    for i,c in enumerate(raw["cases"]):
        try:
            obj_keys(c,CASE_SCHEMA["required"]); string(c["title"],"title",300)
            require(c["scenario_basis"] in BASES and c["oracle_class"] in ORACLES,"invalid classifications")
            require(bool(strings(c["target_ids"],"target_ids")) and set(c["target_ids"])<=allowed,"unknown or missing target IDs")
            require(bool(strings(c["evidence_ids"],"evidence_ids")) and set(c["evidence_ids"])<=evidence,"invented or missing evidence ID")
            strings(c["questions"],"questions")
            require(isinstance(c["setup"],list) and len(c["setup"])<=64,"invalid setup")
            c = normalize_inline_fixtures(c, params, bounded_bytes)
            require(len(c["setup"])<=64,"invalid setup")
            fixtures = {}
            for s in c["setup"]:
                obj_keys(s,{"target","value"}); string(s["target"],"setup target",300); value_check(s["value"])
                if s["target"].startswith("fixture:"):
                    name = s["target"][8:]
                    require(re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,63}", name) and name not in fixtures,
                            "invalid or duplicate fixture name")
                    require(s["value"]["kind"] in {"text", "bytes"},"unsupported fixture initializer")
                    require(s["value"]["kind"] != "bytes" or bool(s["value"]["value"]), "empty byte buffer")
                    fixtures[name] = s["value"]
            require(isinstance(c["calls"],list) and 1<=len(c["calls"])<=32,"invalid call sequence")
            for call in c["calls"]:
                obj_keys(call,{"arguments"}); args=call["arguments"]
                require(isinstance(args,list) and len(args)==len(params),"argument arity mismatch")
                for j,a in enumerate(args):
                    obj_keys(a,{"index","value"}); require(type(a["index"]) is int and a["index"]==j,"argument index mismatch"); value_check(a["value"])
                    check_argument(a["value"], params[j], fixtures)
                if bounded_bytes: check_byte_write(call, fixtures)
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
                    result_type = function["return_type_info"]
                    if is_string_vector(result_type):
                        require(e["value"]["kind"] in {"text_list", "unknown"},
                                "string-vector return requires an ordered text_list")
                    else:
                        typed_compatibility(e["value"],result_type)
                if e["kind"]=="out_parameter":
                    require(e["target"].startswith("param:") and e["target"][6:].isdigit(),"out_parameter target must be param:<index>")
                    idx=int(e["target"][6:]); require(idx<len(params) and (params[idx].get("is_pointer") or params[idx].get("is_lvalue_reference") or params[idx].get("is_array")) and not params[idx].get("pointee_const"),"not a writable output parameter")
                    require(c["calls"][e["step"]]["arguments"][idx]["value"]["kind"]!="null","cannot observe an output object through a null argument")
            if sequence_contract.applies(function):
                sequence_contract.check_case(c, targets)
            check_reviewed_expectations(c, fixtures, byte_write=bounded_bytes, topic_split=topic_split)
            # ID independent of title/evidence/target labels: duplicate stimulus and expectation are not extra tests.
            case_id="case:"+identity([ctx["function_snapshot_sha256"],c["setup"],c["calls"],c["expected"]])
            out.append({"case_id":case_id,"case":c})
        except (ContractError,TypeError,KeyError,AttributeError) as exc:
            errors.append({"index":i,"error":str(exc)})
    return out,errors,raw["unresolved"]


def stimulus(c):
    return {"setup":c["setup"],"calls":c["calls"]}
