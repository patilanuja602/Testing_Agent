"""Independent reviewed behavioral expectations; never execute client C/C++ or model code.
Exact stimulus rules support arbitrary reviewed state sequences. Restricted integer expression
rules are separately authored by a reviewer from approved specifications, not source mining.
"""
from __future__ import annotations
from .common import *
from .contracts import stimulus, value_check

class Undefined(ContractError): pass


def evaluate(expr, args, bounds, depth=0, state=None, next_state=None):
    require(depth<=24,"expression depth exceeded")
    lo,hi=bounds
    def checked(x):
        if type(x) is not int or not lo<=x<=hi: raise Undefined("integer overflow/out of reviewed domain")
        return x
    require(isinstance(expr,dict),"invalid expression node")
    op=expr.get("op")
    if op=="const":
        obj_keys(expr,{"op","value"}); return checked(expr["value"])
    if op=="arg":
        obj_keys(expr,{"op","index"}); i=integer(expr["index"],"arg index",0,len(args)-1); return checked(args[i])
    if op in {"state","next_state"}:
        obj_keys(expr,{"op","name"}); name=string(expr["name"],"state name",200)
        env=state if op=="state" else next_state
        require(env is not None and name in env,"unavailable state reference")
        return checked(env[name])
    if op=="if":
        obj_keys(expr,{"op","condition","then","else"}); cond=evaluate(expr["condition"],args,bounds,depth+1,state,next_state)
        return evaluate(expr["then" if cond else "else"],args,bounds,depth+1,state,next_state)
    if op=="neg":
        obj_keys(expr,{"op","value"}); return checked(-evaluate(expr["value"],args,bounds,depth+1,state,next_state))
    if isinstance(op,str) and op.startswith("uint_"):
        # Explicit reviewed bit width, not implicit C promotions or guessed ABI.
        unary=op=="uint_not"
        obj_keys(expr,{"op","width","value"} if unary else {"op","width","left","right"})
        width=integer(expr["width"],"unsigned width",1,64); mask=(1<<width)-1
        def operand(node):
            value=evaluate(node,args,bounds,depth+1,state,next_state)
            if not 0<=value<=mask:raise Undefined("operand outside reviewed unsigned width")
            return value
        if unary:return checked(mask^operand(expr["value"]))
        a=operand(expr["left"]);b=operand(expr["right"])
        if op=="uint_add":return checked((a+b)&mask)
        if op=="uint_sub":return checked((a-b)&mask)
        if op=="uint_mul":return checked((a*b)&mask)
        if op=="uint_and":return checked(a&b)
        if op=="uint_or":return checked(a|b)
        if op=="uint_xor":return checked(a^b)
        if op in {"uint_shl","uint_shr"}:
            if b>=width:raise Undefined("shift outside reviewed unsigned width")
            return checked(((a<<b)&mask) if op=="uint_shl" else a>>b)
        if op in {"uint_div","uint_mod"}:
            if not b:raise Undefined("unsigned division by zero")
            return checked(a//b if op=="uint_div" else a%b)
        raise ContractError("unsupported unsigned oracle operation")
    obj_keys(expr,{"op","left","right"}); a=evaluate(expr["left"],args,bounds,depth+1,state,next_state)
    if op=="and" and not a: return 0
    if op=="or" and a: return 1
    b=evaluate(expr["right"],args,bounds,depth+1,state,next_state)
    if op=="add": return checked(a+b)
    if op=="sub": return checked(a-b)
    if op=="mul": return checked(a*b)
    if op in {"div","mod"}:
        if b==0: raise Undefined("division by zero")
        q=checked((abs(a)//abs(b))*(-1 if (a<0)!=(b<0) else 1))
        return q if op=="div" else checked(a-q*b)
    if op=="eq": return int(a==b)
    if op=="ne": return int(a!=b)
    if op=="lt": return int(a<b)
    if op=="le": return int(a<=b)
    if op=="gt": return int(a>b)
    if op=="ge": return int(a>=b)
    if op=="and": return int(bool(a) and bool(b))
    if op=="or": return int(bool(a) or bool(b))
    raise ContractError("unsupported oracle operation")


def validate_state_rule(rule):
    require(rule["oracle_class"]=="DERIVED","state oracle must be DERIVED")
    bounds=rule["bounds"]; require(isinstance(bounds,list) and len(bounds)==2,"invalid bounds")
    lo=integer(bounds[0],"min",-(1<<63),0);hi=integer(bounds[1],"max",1,(1<<64)-1)
    require(isinstance(rule["setup"],list) and len(rule["setup"])<=64,"invalid reviewed setup")
    for x in rule["setup"]: obj_keys(x,{"target","value"});string(x["target"],"setup target",300);value_check(x["value"])
    initial=rule["initial_state"];require(isinstance(initial,dict) and 1<=len(initial)<=64,"invalid initial state")
    for name,value in initial.items():string(name,"state name",200);integer(value,"initial state",lo,hi)
    require(rule["transition_policy"] in {"exclusive","first_match"},"transition precedence must be explicit")
    require(isinstance(rule["transitions"],list) and 1<=len(rule["transitions"])<=128,"invalid transitions")
    seen=set()
    for t in rule["transitions"]:
        obj_keys(t,{"id","guard","updates","observations"});tid=string(t["id"],"transition ID",200);require(tid not in seen,"duplicate transition ID");seen.add(tid)
        require(isinstance(t["guard"],dict) and isinstance(t["updates"],dict) and t["updates"].keys()<=initial.keys(),"invalid guard/updates")
        require(all(isinstance(x,dict) for x in t["updates"].values()),"invalid update expression")
        require(isinstance(t["observations"],list) and 1<=len(t["observations"])<=64,"missing transition observations")
        keys=set()
        for o in t["observations"]:
            obj_keys(o,{"kind","target","expression"});require(o["kind"] in {"return","state","out_parameter","error"},"unsupported state observation")
            target=string(o["target"],"observation target",300);key=(o["kind"],target);require(key not in keys,"duplicate transition observation");keys.add(key)
            require(isinstance(o["expression"],dict),"invalid observation expression")


def state_expectations(rule,case):
    """Return independent sequence outcomes, or None when the stimulus is outside scope.
    Every case restarts from the explicitly reviewed initial state; updates are simultaneous.
    Guards evaluate against pre-call state. First-match is used only if the spec says so.
    """
    if canonical(case["setup"])!=canonical(rule["setup"]):return None
    state=dict(rule["initial_state"]);results=[];bounds=rule["bounds"]
    for step,call in enumerate(case["calls"]):
        vals=[a["value"] for a in call["arguments"]]
        if any(v["kind"]!="int" for v in vals):return None
        args=[v["value"] for v in vals]; choices=[]
        for t in rule["transitions"]:
            if evaluate(t["guard"],args,bounds,state=state):
                choices.append(t)
                if rule["transition_policy"]=="first_match":break
        if not choices:raise Undefined(f"no reviewed transition at call {step}")
        if len(choices)>1:raise Undefined(f"overlapping reviewed transitions at call {step}")
        t=choices[0];new=dict(state)
        for name,expr in t["updates"].items():new[name]=evaluate(expr,args,bounds,state=state)
        for obs in t["observations"]:
            value=evaluate(obs["expression"],args,bounds,state=state,next_state=new)
            results.append({"step":step,"kind":obs["kind"],"target":obs["target"],"value":{"kind":"int","value":value}})
        state=new
    return results


class OracleRegistry:
    def __init__(self, manifest, project, chunks):
        obj_keys(manifest,{"version","project","rules"})
        require(manifest["version"]=="1.0" and manifest["project"]==project,"oracle scope/version mismatch")
        require(isinstance(manifest["rules"],list) and len(manifest["rules"])<=10000,"invalid oracle rules")
        self.rules=[]; self.project=project
        self.evidence={c.evidence_id:c for c in chunks if c.category=="PROJECT_REQUIREMENT"}; seen=set()
        for r in manifest["rules"]:
            obj_keys(r,{"rule_id","kind","function_id","configuration","function_snapshot_sha256","evidence_ids","status","reviewer","approval_id","oracle_class"}, {"stimulus","expected","bounds","expression","domain","initial_state","setup","transition_policy","transitions"})
            rid=string(r["rule_id"],"rule_id",200); require(rid not in seen,"duplicate rule_id"); seen.add(rid)
            require(r["status"]=="APPROVED" and r["oracle_class"] in {"SPECIFIED","DERIVED"},"unapproved oracle")
            for k in ("reviewer","approval_id","function_id","configuration"): string(r[k],k,1000)
            digest(r["function_snapshot_sha256"],"function snapshot")
            ids=strings(r["evidence_ids"],"oracle evidence")
            require(ids and set(ids)<=self.evidence.keys(),"oracle lacks approved project requirement evidence")
            for eid in ids:
                c=self.evidence[eid]; require(r["function_id"] in c.function_ids and r["configuration"] in c.configurations,"oracle evidence scope mismatch")
            if r["kind"]=="exact":
                obj_keys(r["stimulus"],{"setup","calls"}); require(isinstance(r["expected"],list) and r["expected"],"empty exact expectation")
                for e in r["expected"]: value_check(e["value"])
            elif r["kind"]=="integer_expression":
                require(r["oracle_class"]=="DERIVED","expression must be DERIVED")
                require(isinstance(r["bounds"],list) and len(r["bounds"])==2,"invalid oracle bounds")
                lo=integer(r["bounds"][0],"min",-(1<<63),(1<<64)-1); integer(r["bounds"][1],"max",lo,(1<<64)-1)
                require(isinstance(r["expression"],dict) and isinstance(r["domain"],dict),"invalid expression/domain")
            elif r["kind"]=="state_machine": validate_state_rule(r)
            else: raise ContractError("unsupported oracle kind")
            self.rules.append(r)

    def check(self, c, ctx, supplied_ids):
        f=ctx["function"]; matches=[]; errors=[]
        for r in self.rules:
            if (r["function_id"],r["configuration"],r["function_snapshot_sha256"])!=(f["function_id"],f["configuration"],ctx["function_snapshot_sha256"]): continue
            # Oracle can independently use approved evidence not retrieved by the generator.
            # But a case cannot claim grounding until that evidence was actually supplied/cited.
            if r["kind"]=="exact":
                if canonical(r["stimulus"])!=canonical(stimulus(c)): continue
                expected=r["expected"]
            elif r["kind"]=="state_machine":
                try: expected=state_expectations(r,c)
                except (ContractError,KeyError,TypeError) as exc:
                    errors.append({"rule_id":r["rule_id"],"reason":str(exc)});continue
                if expected is None:continue
            else:
                if c["setup"] or len(c["calls"])!=1: continue
                vals=[a["value"] for a in c["calls"][0]["arguments"]]
                if any(v["kind"]!="int" for v in vals): continue
                args=[v["value"] for v in vals]
                try:
                    if not evaluate(r["domain"],args,r["bounds"]): continue
                    x=evaluate(r["expression"],args,r["bounds"])
                except (ContractError,KeyError,TypeError) as exc:
                    errors.append({"rule_id":r["rule_id"],"reason":str(exc)}); continue
                expected=[{"step":0,"kind":"return","target":"return","value":{"kind":"int","value":x}}]
            matches.append((r,expected))
        if errors: return {"status":"ORACLE_ERROR_OR_UNDEFINED","details":errors}
        if not matches: return {"status":"UNVERIFIED","details":["No matching independently reviewed oracle"]}
        if len({identity(e) for _,e in matches})>1: return {"status":"CONFLICT","details":[r["rule_id"] for r,_ in matches]}
        r,expected=matches[0]; ids=sorted({eid for rule,_ in matches for eid in rule["evidence_ids"]})
        details={"rule_ids":[rule["rule_id"] for rule,_ in matches],"expected":expected,"evidence_ids":ids,"oracle_classes":sorted({rule["oracle_class"] for rule,_ in matches})}
        if canonical(c["expected"])!=canonical(expected): return {"status":"CONTRADICTED",**details}
        if not set(ids)<=set(c["evidence_ids"])&set(supplied_ids): return {"status":"MISSING_GROUNDING",**details}
        if c["oracle_class"] not in details["oracle_classes"]: return {"status":"CLASSIFICATION_MISMATCH",**details}
        if c["questions"] or any(e["value"]["kind"]=="unknown" for e in c["expected"]) or any(a["value"]["kind"]=="unknown" for call in c["calls"] for a in call["arguments"]) or any(s["value"]["kind"]=="unknown" for s in c["setup"]): return {"status":"REVIEW_REQUIRED",**details}
        return {"status":"EXPECTATION_VERIFIED",**details}
