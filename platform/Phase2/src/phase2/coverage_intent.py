"""Coverage-directed test design, not instrumentation or a coverage certificate.

Phase 1 supplies branch/condition facts, not a complete statement inventory or
CFG. Preserve this limitation in every new target and in the output contract.
"""
from .common import require, strings

CRITERIA = ('statement', 'branch', 'mcdc')
LABELS = {'statement': 'Statement coverage', 'branch': 'Branch coverage', 'mcdc': 'MC/DC'}
DECISIONS = {'if','if_stmt','if_statement','else_if','while','while_stmt','for',
             'for_stmt','do','do_stmt','do_while','conditional','ternary','conditional_operator'}
LOGICAL = {'logical_and','logical_or','logical_operator','logical_not'}


def normalize_criteria(value):
    """Strict explicit nonempty selection with stable ordering."""
    strings(value, 'coverage criteria', 3)
    require(bool(value) and set(value) <= set(CRITERIA), 'select at least one valid coverage criterion')
    return [x for x in CRITERIA if x in value]


def extra_targets(function, criteria):
    facts = [b for b in function['branch_facts'] if b.get('is_compile_time') is not True]
    result = []
    if 'statement' in criteria:
        result.append({'id':'statement:function','criterion':'statement',
                       'description':'Design test inputs to exercise each reachable executable statement in the source body, including assignments, calls, returns, error and cleanup paths. Identify gaps; no exhaustive AST statement inventory is available.'})
        for b in facts:
            if b.get('body_range') or b.get('construct_kind') in {'else','case','default','catch'}:
                result.append({'id':f"statement:{b['fact_id']}:region",'criterion':'statement','fact_id':b['fact_id'],
                               'description':f"Exercise reachable statements in this {b.get('construct_kind','control')} region; consider entry and early exit."})
    if 'mcdc' in criteria:
        result.append({'id':'mcdc:inventory','criterion':'mcdc','requires_pair':False,
                       'description':'Inspect the source for runtime Boolean decisions (including Boolean return/assignment expressions where applicable). Identify atomic conditions and report any unsupported or missing decision facts; propose independence pairs, not a coverage claim.'})
        for b in facts:
            kind = str(b.get('construct_kind','')).casefold()
            condition = b.get('condition') or {}
            if kind not in DECISIONS | LOGICAL or not condition.get('text'):
                continue
            result.append({'id':f"mcdc:{b['fact_id']}:independence",'criterion':'mcdc','requires_pair':True,'fact_id':b['fact_id'],
                           'description':f"For this {kind} decision/expression, propose independent input pairs for each atomic condition: change that condition and the decision outcome, keep other conditions fixed as applicable. Account for short circuit, coupled conditions, state and infeasibility; report unresolved pairs."})
    return result
