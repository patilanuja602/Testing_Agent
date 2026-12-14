"""Selection accountability regressions. Synthetic source snapshots, no real LLM."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from integration.paths import ROOT, create_job, save_new_bytes
from integration.progressive import materialize_selection, PREVIEW, targets_for
from integration import workflow
from integration.knowledge_admin import initialize
from phase2.common import canonical, identity, file_sha, read_json, write_new, ContractError
from phase2.phase1_ingestion import build_selection
from phase2.source_verify import verify_selection
from phase2.preflight import readiness
from phase2.knowledge import Retriever
from phase2.oracles import OracleRegistry
from phase2.context import function_context
from phase2.pipeline import run_function
from phase2.model import FixtureModel
from phase2.dispatch_scope import partition
from phase2.store import verify_export

FIX=ROOT/'Phase2/examples/synthetic'

class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.report=read_json(FIX/'phase1_export.json')
        self.f=self.report['functions'][0]
        self.cfg=read_json(FIX/'config.json')
        self.ret=Retriever([])
        self.oracles=OracleRegistry({'version':'1.0','project':self.report['project_name'],'rules':[]},self.report['project_name'],[])
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
    def select(self, exploratory=False, **kwargs):
        return build_selection(canonical(self.report),mode=kwargs.pop('mode','all'),allow_warning_candidates=exploratory,**kwargs)
    def warning(self):
        self.f['analysis_status']='Warning'
        self.f['warnings']=['Synthetic compiler warning for policy test']
    def test_warning_opt_in_with_complete_source(self):
        self.warning()
        self.assertEqual(self.select()['rows'][0]['readiness'],'needs_review')
        row=self.select(True)['rows'][0]
        self.assertEqual(row['readiness'],'ready_for_context')
        self.assertEqual(row['reasons'],['ANALYSIS_REVIEW_REQUIRED'])
        self.assertEqual(verify_selection(self.select(True),FIX)['0']['status'],'FILE_AND_BODY_BYTES_VERIFIED')
    def test_missing_source_not_promoted(self):
        self.warning();self.f['source_metadata']['source_body']=''
        self.assertEqual(self.select(True)['rows'][0]['readiness'],'needs_review')
        self.assertIn('SOURCE_BODY_UNAVAILABLE',self.select(True)['rows'][0]['reasons'])
    def test_failure_and_variants_not_promoted(self):
        self.warning();self.f['analysis_status']='Failed'
        self.assertEqual(self.select(True)['rows'][0]['readiness'],'needs_review')
        self.f['analysis_status']='Warning';self.f['configuration_metadata']={'ambiguous':{}}
        self.assertEqual(self.select(True)['rows'][0]['readiness'],'needs_review')
    def test_range_keeps_warning_and_unknown_outside_known_range(self):
        second=copy.deepcopy(self.f);second['function_id']+='-unknown';second['ccn']=None
        self.report['functions'].append(second);self.report['summary']['functions_total']=2
        self.warning()
        s=self.select(True,mode='range',threshold=1,upper_threshold=1)
        self.assertEqual([r['selection'] for r in s['rows']],['selected','unclassified'])
        self.assertEqual(self.select(True)['counts']['selected'],2)
    def test_warning_materialization_is_requested(self):
        self.warning()
        self.report['details']={'metadata_stage':PREVIEW}
        j=self.root/'job';j.mkdir();write_new(j/'phase1_export.json',self.report)
        with patch('integration.progressive.verify_job',return_value={'metadata_stage':PREVIEW}),patch('integration.progressive.materialize',return_value=j/'enriched.json') as m:
            self.assertEqual(materialize_selection(j,'range',1,1),j/'enriched.json')
            self.assertEqual(m.call_args.args[1],targets_for([self.f]))
    def test_warning_candidate_reaches_model_with_review_label(self):
        self.warning();s=self.select(True);r=s['rows'][0]
        ctx=function_context(r,s['phase1_export_sha256'])
        cases=read_json(FIX/'responses.json')[0]['cases']
        for c in cases:
            c['evidence_ids']=[ctx['source_id']]
            c['oracle_class']='CHARACTERIZATION'
            c['scenario_basis']='LOGICAL_INVARIANT'
        # Match actual allowed scenario_basis contract (source-derived candidate).
        model=FixtureModel([{'cases':cases,'unresolved':[]}],context_size=64000,max_output=1500)
        result=run_function(r,s['phase1_export_sha256'],s['project_name'],self.ret,model,self.oracles,attempts=1,source_verification=verify_selection(s,FIX))
        self.assertEqual(model.index,1)
        self.assertEqual(result['source_readiness'],'PROVISIONAL_COMPILER_WARNING')
        self.assertTrue(result['cases'],result.get('attempts'))
        self.assertTrue(all(c['semantic_review']=='SOURCE_ANALYSIS_WARNING_REVIEW_REQUIRED' for c in result['cases']))
    def test_partition_strict_vs_exploratory_and_hash_integrity(self):
        self.warning();s=self.select(True);v=verify_selection(s,FIX)
        pre=readiness(s,FIX,self.ret,self.oracles,self.cfg,fixture=True)
        self.assertEqual(pre['rows'][0]['state'],'EVIDENCE_GAPS')
        self.assertEqual(partition(s,pre,v,exploratory=True)[0],[0])
        eligible,blocked=partition(s,pre,v,exploratory=False)
        self.assertEqual(eligible,[]);self.assertEqual(blocked[0]['status'],'EVIDENCE_REVIEW_REQUIRED')
        with self.assertRaises(ContractError):partition(s,pre,{},exploratory=True)
    def test_all_blocked_export_does_not_contact_model(self):
        self.warning();self.f['source_metadata']['source_body']=''
        j=create_job(self.root/'runs')
        save_new_bytes(j/'sources/bounded_add.c',(FIX/'bounded_add.c').read_bytes())
        write_new(j/'phase1_export.json',self.report)
        write_new(j/'analysis_manifest.json',{'version':'1.0','report_sha256':file_sha(j/'phase1_export.json'),'files':{'bounded_add.c':file_sha(j/'sources/bounded_add.c')}})
        kn=self.root/'knowledge';initialize(kn,self.report['project_name'])
        with patch('phase2.cli.LocalLlama',side_effect=AssertionError('unexpected model initialization')):
            d=workflow.generate(j,kn,kn/'config.json',exploratory=True,trial='blocked-test')
        run=read_json(d/'run.json')
        self.assertTrue(verify_export(run))
        self.assertEqual(run['snapshot']['model']['backend'],'NO_MODEL_DISPATCH')
        self.assertEqual(len(run['results']),1)
        self.assertEqual(run['results'][0]['status'],'SOURCE_REVIEW_REQUIRED')
        self.assertIn('SOURCE_BODY_UNAVAILABLE',run['results'][0]['reasons'])
        self.assertTrue((d/'test_cases.xlsx').exists())

    def test_mixed_range_dispatches_every_usable_row_and_accounts_for_all(self):
        # Two distinct source functions, plus a deliberately incomplete third snapshot.
        # No real compiler or LLM claim: source bytes and policy are exercised with a fixture adapter.
        j=create_job(self.root/'runs')
        original=(FIX/'bounded_add.c').read_bytes()
        source_files={}
        for name,status in [('bounded_add','Successful'),('bounded_alt','Warning'),('bounded_bad','Warning')]:
            fn=copy.deepcopy(self.f)
            fn=json.loads(json.dumps(fn).replace('bounded_add',name))
            raw=original.replace(b'bounded_add',name.encode())
            fn['source_metadata']['file_sha256']=__import__('hashlib').sha256(raw).hexdigest()
            fn['analysis_status']=status
            fn['warnings']=[] if status=='Successful' else ['Synthetic warning']
            if name=='bounded_bad':fn['source_metadata']['source_body']=''
            source_files[fn['file']]=raw
            if name=='bounded_add':self.report['functions']=[fn]
            else:self.report['functions'].append(fn)
        self.report['summary']['functions_total']=3
        for name,raw in source_files.items():save_new_bytes(j/'sources'/name,raw)
        write_new(j/'phase1_export.json',self.report)
        write_new(j/'analysis_manifest.json',{'version':'1.0','report_sha256':file_sha(j/'phase1_export.json'),'files':{name:file_sha(j/'sources'/name) for name in source_files}})
        kn=self.root/'knowledge';initialize(kn,self.report['project_name'])
        gguf=self.root/'test.gguf';gguf.write_bytes(b'MOCK ONLY NOT MODEL WEIGHTS')
        cfg=read_json(kn/'config.json')
        cfg.update(batch_size=3,attempts=1,max_cases=3)
        cfg['model'].update(gguf_path=str(gguf),gguf_sha256=file_sha(gguf),operator_attestation='MOCK TEST ONLY')
        config=kn/'local.json';write_new(config,cfg)
        selection=build_selection((j/'phase1_export.json').read_bytes(),mode='range',threshold=1,upper_threshold=1,allow_warning_candidates=True)
        responses=[]
        for row in selection['rows'][:2]:
            ctx=function_context(row,selection['phase1_export_sha256'])
            cases=read_json(FIX/'responses.json')[0]['cases']
            for c in cases:
                c['evidence_ids']=[ctx['source_id']];c['oracle_class']='CHARACTERIZATION';c['scenario_basis']='LOGICAL_INVARIANT'
            responses.append({'cases':cases,'unresolved':[]})
        model=FixtureModel(responses,context_size=64000,max_output=1500)
        with patch('phase2.cli.LocalLlama',return_value=model):
            d=workflow.generate(j,kn,config,mode='range',threshold=1,upper_threshold=1,exploratory=True,trial='mixed-test')
        run=read_json(d/'run.json');self.assertTrue(verify_export(run))
        self.assertEqual(model.index,2)
        self.assertEqual(run['snapshot']['selection_counts']['selected'],3)
        self.assertEqual([r['status'] for r in run['results']],['CANDIDATES_REVIEW_REQUIRED','CANDIDATES_REVIEW_REQUIRED','SOURCE_REVIEW_REQUIRED'])
        self.assertEqual(run['results'][1]['source_readiness'],'PROVISIONAL_COMPILER_WARNING')
        self.assertIn('SOURCE_BODY_UNAVAILABLE',run['results'][2]['reasons'])

if __name__=='__main__':unittest.main()
