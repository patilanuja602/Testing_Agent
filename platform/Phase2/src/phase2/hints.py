"""Deterministic boundary suggestions for simple source comparisons, not reachability proof.
No symbolic execution, no target ABI inference, no evaluation of arbitrary C expressions.
"""
import re

SIMPLE=re.compile(r"^\s*(?:\(\s*)?([A-Za-z_]\w*)\s*(<=|>=|==|!=|<|>)\s*(-?\d{1,19})\s*(?:\)\s*)?$")
REVERSE=re.compile(r"^\s*(?:\(\s*)?(-?\d{1,19})\s*(<=|>=|==|!=|<|>)\s*([A-Za-z_]\w*)\s*(?:\)\s*)?$")
REVERSED={"<":">",">":"<","<=":">=",">=":"<=","==":"==","!=":"!="}


def boundary_hints(function):
    params={p.get('name'):p for p in function['parameters_info'] if p.get('name') and not (p.get('is_pointer') or p.get('is_array') or p.get('is_lvalue_reference') or p.get('is_rvalue_reference'))}
    hints=[]
    for fact in function['branch_facts']:
        if fact.get('is_compile_time') or fact.get('condition') is None:continue
        cond=fact['condition']
        if cond.get('is_macro_expanded') or cond.get('availability') not in {None,'available'}:continue
        text=cond.get('text') or '';match=SIMPLE.fullmatch(text)
        if match:name,op,n=match.groups()
        else:
            rev=REVERSE.fullmatch(text)
            if not rev:continue
            n,op,name=rev.groups();op=REVERSED[op]
        if name not in params:continue
        p=params[name]; typ=p.get('canonical_type') or p.get('type_spelling') or ''
        # Only integral comparisons with explicit literal; do not assume int width.
        if not re.fullmatch(r'(?:unsigned |signed )?(?:char|short(?: int)?|int|long(?: long)?(?: int)?)',typ):continue
        k=int(n); vals=[x for x in (k-1,k,k+1) if not (typ.startswith('unsigned ') and x<0)]
        hints.append({'fact_id':fact['fact_id'],'parameter_index':p['index'],'operator':op,'literal':k,'candidate_values':vals,'status':'SUGGESTION_ONLY_CHECK_DOMAIN_ABI_AND_PATH'})
    return hints
