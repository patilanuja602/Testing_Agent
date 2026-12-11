"""Offline contracts, real filesystem and fault injection; no fake native speed claims."""
import copy
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from integration.paths import ROOT, create_job, save_new_bytes, verify_job
from integration.progressive import (assert_replay, core_projection, materialize,
    materialize_selection, inspect_function, preview_readiness, targets_for, PREVIEW)
from phase2.common import ContractError, read_json, write_new, file_sha, canonical
from phase2.phase1_ingestion import build_selection

FIX=ROOT/'Phase2/examples/synthetic'


def backend():
    # The path cache and PendingUnit do not need the optional native dependency.
    name='_candidate_backend_cache_test'
    if name not in sys.modules:
        spec=importlib.util.spec_from_file_location(name,ROOT/'Phase1/core/complexity/clang_backend.py')
        mod=importlib.util.module_from_spec(spec);sys.modules[name]=mod;spec.loader.exec_module(mod)
    return sys.modules[name]


class PathCacheTests(unittest.TestCase):
    def test_scope_is_bounded_and_released(self):
        cb=backend()
        with patch.object(cb.os.path,'realpath',side_effect=lambda x: '/r/'+str(x)) as real:
            @cb._scoped_paths
            def work():
                for _ in range(100):self.assertEqual(cb._real('a'),'/r/a')
                self.assertEqual(real.call_count,1)
                for n in range(9000):cb._real(str(n))
                self.assertEqual(len(cb._path_cache.get()),8192)
            work();self.assertIsNone(cb._path_cache.get())
    def test_symlink_changes_visible_between_scopes(self):
        cb=backend()
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);a=d/'a';b=d/'b';a.touch();b.touch();link=d/'link';link.symlink_to(a)
            read=cb._scoped_paths(lambda: cb._real(str(link)))
            self.assertEqual(read(),str(a));link.unlink();link.symlink_to(b);self.assertEqual(read(),str(b))
    def test_exception_restores_cache(self):
        cb=backend()
        @cb._scoped_paths
        def boom():cb._real('/tmp');raise RuntimeError('failure')
        with self.assertRaises(RuntimeError):boom()
        self.assertIsNone(cb._path_cache.get())
    def test_pending_unit_finishes_once_and_drops_native_handles(self):
        cb=backend();r=cb.UnitResult('a.c','C',[]);p=cb.PendingUnit(r,object(),object(),{'a.c'})
        with patch.object(cb,'_finish_unit') as finish:
            self.assertIs(p.finish(),r);self.assertIs(p.finish(),r);self.assertEqual(finish.call_count,1)
        self.assertIsNone(p.tu);self.assertIsNone(p.index)
    def test_pending_error_cannot_expose_partial_results(self):
        cb=backend();r=cb.UnitResult('a.c','C',[],functions=[object()]);p=cb.PendingUnit(r,object(),object(),set())
        with patch.object(cb,'_finish_unit',side_effect=RuntimeError('bad TU')):
            with self.assertRaises(RuntimeError):p.finish()
        self.assertFalse(p.finish().functions);self.assertTrue(r.fatal);self.assertIsNone(p.tu)


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.job=create_job(Path(self.tmp.name));self.full=read_json(FIX/'phase1_export.json')
        self.preview=copy.deepcopy(self.full);self.preview['details']={'metadata_stage':PREVIEW}
        self.src=(FIX/'bounded_add.c').read_bytes()
        self.f=self.preview['functions'][0]
        self.target=targets_for([self.f]);self.raw=self.job/'analysis_inputs/0/bounded_add.c'
        save_new_bytes(self.raw,self.src);save_new_bytes(self.job/'sources/bounded_add.c',self.src)
        write_new(self.job/'phase1_export.json',self.preview)
        self.m={'version':'1.0','files':{'bounded_add.c':file_sha(self.raw)},'report_sha256':file_sha(self.job/'phase1_export.json'),
                'metadata_stage':PREVIEW,'replay_inputs':[{'path':'analysis_inputs/0/bounded_add.c','sha256':file_sha(self.raw)}],
                'project':self.preview['project_name'],'languages':['C'],'report_threshold':1,'build_flags':'-std=c11',
                'selected_paths':['bounded_add.c'],'configuration_selection':{},'command_assignments':{}}
        write_new(self.job/'analysis_manifest.json',self.m)
        self.calls=[]
    def fake_analysis(self,job,inputs,*args,**kwargs):
        # Simulates the subprocess contract, not C++ parsing or inference.
        self.calls.append(kwargs['metadata_targets']);self.assertEqual(inputs,[self.raw]);self.assertEqual(args[3],'-std=c11')
        result=copy.deepcopy(self.full);result['details']={'metadata_stage':'SELECTIVE_MATERIALIZATION'}
        save_new_bytes(job/'sources/bounded_add.c',self.src);write_new(job/'phase1_export.json',result)
        m={**self.m,'metadata_stage':'SELECTIVE_MATERIALIZATION','report_sha256':file_sha(job/'phase1_export.json')}
        write_new(job/'analysis_manifest.json',m);return m
    def test_preview_cannot_dispatch_even_when_metadata_is_present(self):
        s=build_selection(canonical(self.preview),mode='all')
        self.assertEqual(s['counts']['ready_for_context'],0)
        self.assertIn('SEMANTIC_METADATA_DEFERRED_MATERIALIZE_FIRST',s['rows'][0]['reasons'])
        self.assertEqual(preview_readiness(self.preview,'all')['counts'],{'SEMANTIC_ENRICHMENT_REQUIRED':1})
    def test_blocked_preview_explains_warning(self):
        f=self.preview['functions'][0];f['analysis_status']='Warning';f['warnings']=['missing header'];f['ccn']=None
        r=preview_readiness(self.preview,'all');self.assertEqual(r['counts'],{'BLOCKED':1})
        self.assertIn('CCN_UNKNOWN',r['rows'][0]['reasons']);self.assertEqual(r['rows'][0]['warnings'],['missing header'])
    def test_replay_caches_and_preserves_original(self):
        with patch('integration.analyze.analyze_job',side_effect=self.fake_analysis):
            p=materialize(self.job,self.target);self.assertEqual(materialize_selection(self.job,'all',None,None),p)
            self.assertEqual(inspect_function(self.job,0),self.full['functions'][0])
        self.assertEqual(len(self.calls),1);self.assertEqual(verify_job(self.job),self.m)
        self.assertEqual(build_selection(p.read_bytes(),mode='all')['counts']['ready_for_context'],1)
    def test_changed_original_upload_blocks_before_replay(self):
        self.raw.write_text('changed')
        with patch('integration.analyze.analyze_job') as fake:
            with self.assertRaisesRegex(ContractError,'original analysis input changed'):materialize(self.job,self.target)
            fake.assert_not_called()
    def test_changed_source_blocks_before_replay(self):
        (self.job/'sources/bounded_add.c').write_text('changed')
        with self.assertRaisesRegex(ContractError,'staged source changed'):materialize(self.job,self.target)
    def test_replay_ccn_warning_or_configuration_changes_are_rejected(self):
        for field,value in [('ccn',99),('warnings',['unexpected']),('configuration','other'),('signature','not_same')]:
            with self.subTest(field=field):
                m=copy.deepcopy(self.full);m['functions'][0][field]=value
                with self.assertRaises(ContractError):assert_replay(self.preview,m)
    def test_replay_failure_leaves_no_published_materialization(self):
        self.full['functions'][0]['ccn']=99
        with patch('integration.analyze.analyze_job',side_effect=self.fake_analysis):
            with self.assertRaises(ContractError):materialize(self.job,self.target)
        self.assertFalse(list((self.job/'materializations').glob('*/phase1_export.json')))
    def test_tampered_cached_report_is_not_reused(self):
        with patch('integration.analyze.analyze_job',side_effect=self.fake_analysis):p=materialize(self.job,self.target)
        p.write_text('{}')
        with self.assertRaisesRegex(ContractError,'export changed'):materialize(self.job,self.target)
    def test_reject_unselected_target(self):
        with self.assertRaisesRegex(ContractError,'target not in preview'):materialize(self.job,[('wrong.c','C','x()')])

if __name__=='__main__':unittest.main()
