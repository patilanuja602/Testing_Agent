"""Per-function dispatch policy; selected rows always have a terminal accounting entry.
This does not authorize execution, repair compiler facts or mark expectations verified.
"""
from .common import require, identity

def partition(selection, preflight, source_verification, *, exploratory):
    require(preflight['selection_sha256']==identity(selection),'preflight selection changed')
    require(preflight['source_verification_sha256']==identity(source_verification),'source verification changed after preflight')
    entries={r['row_index']:r for r in preflight['rows']}
    require(len(entries)==len(preflight['rows'])==len(selection['rows']),'preflight row accounting mismatch')
    eligible=[]; blocked=[]
    for row in selection['rows']:
        entry=entries[row['row_index']]
        require(all(entry[k]==row[k] for k in ('row_index','function_id','selection','ccn')),'preflight function identity mismatch')
        if row['selection']!='selected': continue
        state=entry.get('state')
        if state=='READY_FOR_MODEL_PROBE' or (exploratory and state=='EVIDENCE_GAPS'):
            require(row['readiness']=='ready_for_context','eligible row lacks source facts')
            require(source_verification.get(str(row['row_index']),{}).get('status')=='FILE_AND_BODY_BYTES_VERIFIED','eligible row lacks verified source bytes')
            eligible.append(row['row_index']); continue
        reasons=list(dict.fromkeys(row['reasons']+entry.get('reasons',[])))
        check=entry.get('source_verification',{})
        if check.get('reason'): reasons.append(check['reason'])
        status='EVIDENCE_REVIEW_REQUIRED' if state=='EVIDENCE_GAPS' else 'SOURCE_REVIEW_REQUIRED'
        blocked.append({'row_index':row['row_index'],'function_id':row['function_id'],'selection':'selected',
                        'ccn':row['ccn'],'status':status,'reasons':reasons+[state or 'UNKNOWN_PREFLIGHT_STATE'],
                        'cases':[],'attempts':[],'unresolved':[{'reason':state or 'UNKNOWN_PREFLIGHT_STATE'}],
                        'source_verification':check,'phase3_execution':'NOT_EXECUTED'})
    return eligible,blocked

def save_blocked(store, blocked):
    for row in blocked:
        idx=row['row_index']
        if store.completed(idx): continue
        store.event('FUNCTION_STARTED',{'row_index':idx,'function_id':row['function_id']})
        store.save(idx,row)

class NoDispatchModel:
    """No HTTP or inference for an all-blocked selection."""
    snapshot={'backend':'NO_MODEL_DISPATCH','reason':'NO_ELIGIBLE_SELECTED_FUNCTIONS'}
    def count(self,*args): raise AssertionError('No-dispatch run attempted tokenization')
    def generate(self,*args): raise AssertionError('No-dispatch run attempted inference')
