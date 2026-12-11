"""Range, priority, folder and fast analysis adapter tests; no real Clang/LLM claims."""
import copy, io, json, sys, tempfile, types, unittest, zipfile
from pathlib import Path
from datetime import datetime
from unittest.mock import patch
from integration.paths import ROOT,P1,create_job,verify_job,selection_dir
from integration.ui_support import complexity_bounds,preview_selection,folder_archive
from integration.analyze import analyze_job
from integration import workflow
from phase2.common import ContractError,read_json,file_sha,write_new
from phase2.phase1_ingestion import build_selection,InputError
from phase2.pipeline import processing_order,run_selection
from phase2.store import Store,verify_export

FIX=ROOT/'Phase2/examples/synthetic'

def report():
    r=read_json(FIX/'phase1_export.json');base=r['functions'][0];r['functions']=[]
    for i,n in enumerate([3,55,1,10,None,10]):
        f=copy.deepcopy(base);f['function_id']=f'fn-{i}';f['ccn']=n;r['functions'].append(f)
    r['summary']['functions_total']=len(r['functions']);return r

def raw(r):return json.dumps(r).encode()

class RangeTests(unittest.TestCase):
    def test_inclusive_and_preview_match(self):
        r=report();self.assertEqual(complexity_bounds(r),(1,55))
        for low,high in [(1,55),(3,10),(10,10),(55,55),(4,9)]:
            with self.subTest(low=low,high=high):
                sel=build_selection(raw(r),mode='range',threshold=low,upper_threshold=high)
                expected=[i for i,f in enumerate(r['functions']) if f['ccn'] is not None and low<=f['ccn']<=high]
                actual=[row['row_index'] for row in sel['rows'] if row['selection']=='selected']
                self.assertEqual(actual,expected);self.assertEqual(sel['counts']['unclassified'],1)
                self.assertEqual(set(i for i,_ in preview_selection(r,'range',low,high)['selected']),set(expected))
    def test_invalid_ranges(self):
        r=report()
        for lo,hi in [(0,55),(1,56),(20,10),(None,10),(1,None),(True,10),(1,True),(1,4.5)]:
            with self.subTest(lo=lo,hi=hi),self.assertRaises(InputError):build_selection(raw(r),mode='range',threshold=lo,upper_threshold=hi)
        with self.assertRaises(InputError):build_selection(raw(r),mode='all',upper_threshold=55)
        with self.assertRaises(ContractError):preview_selection(r,'range',1,56)
    def test_all_and_unknown(self):
        r=report();s=build_selection(raw(r),mode='all');self.assertEqual(s['counts']['selected'],6);self.assertEqual(s['rows'][4]['readiness'],'needs_review');self.assertEqual(preview_selection(r,'all')['unknown'],1)
        self.assertEqual([x['row_index'] for x in processing_order(s['rows'])],[1,3,5,0,2,4])
    def test_equal_bounds_and_unknown_only(self):
        r=report();r['functions']=[r['functions'][1]];r['summary']['functions_total']=1
        self.assertEqual(complexity_bounds(r),(55,55));self.assertEqual(build_selection(raw(r),mode='range',threshold=55,upper_threshold=55)['counts']['selected'],1)
        r['functions'][0]['ccn']=None;self.assertIsNone(complexity_bounds(r))
        with self.assertRaises(InputError):build_selection(raw(r),mode='range',threshold=1,upper_threshold=1)
    def test_range_output_paths_separate(self):
        p=Path('/tmp/job');self.assertNotEqual(selection_dir(p,'range',1,10),selection_dir(p,'range',1,11))
        with self.assertRaises(ContractError):selection_dir(p,'range',10,1)
    def test_generation_dispatch_order_and_audit_original_indices(self):
        r=report();s=build_selection(raw(r),mode='range',threshold=3,upper_threshold=55);seen=[]
        def fake(row,*a,**k):
            seen.append(row['row_index']);return {'row_index':row['row_index'],'selection':row['selection'],'status':'FAKE_ORDER_TEST','cases':[]}
        with tempfile.TemporaryDirectory() as d:
            with Store(Path(d)/'run.sqlite',{'selection_counts':s['counts']}) as st,patch('phase2.pipeline.run_function',side_effect=fake):
                out=run_selection(s,None,None,None,st);self.assertEqual(seen,[1,3,5,0,2,4]);self.assertTrue(verify_export(out))
                self.assertEqual([x['row_index'] for x in out['results']],list(range(6)))
                seen.clear();self.assertEqual(run_selection(s,None,None,None,st),out);self.assertFalse(seen)
    def test_integration_select_range_with_snapshot_verification(self):
        with tempfile.TemporaryDirectory() as d:
            j=create_job(Path(d));(j/'sources').mkdir();(j/'phase1_export.json').write_bytes(raw(report()));write_new(j/'analysis_manifest.json',{'version':'1.0','files':{},'report_sha256':file_sha(j/'phase1_export.json')})
            self.assertEqual(workflow.select(j,'range',3,10)['counts']['selected'],3)
            (j/'phase1_export.json').write_text('{}')
            with self.assertRaises(ContractError):workflow.select(j,'range',3,10)

class Upload(io.BytesIO):
    def __init__(self,name,data=b'int f(void){return 0;}'):super().__init__(data);self.name=name

class FolderTests(unittest.TestCase):
    def test_relative_paths_retained(self):
        with tempfile.TemporaryDirectory() as d:
            path=folder_archive([Upload('root/src/f.c'),Upload('root/include/f.h'),Upload('root/package.json',b'{}')],Path(d)/'folder.zip')
            with zipfile.ZipFile(path) as z:self.assertEqual(z.namelist(),['root/src/f.c','root/include/f.h']);self.assertEqual(z.read('root/src/f.c'),b'int f(void){return 0;}')
    def test_bad_folder_paths(self):
        with tempfile.TemporaryDirectory() as d:
            for files in ([Upload('../f.c')],[Upload('/f.c')],[Upload('a/F.c'),Upload('a/f.c')],[Upload('C:/f.c')],[Upload('a//f.c')]):
                with self.subTest(files=files),self.assertRaises(ContractError):folder_archive(files,Path(d)/'folder.zip')

class FastAdapterTests(unittest.TestCase):
    def test_fast_display_does_not_call_workbook_or_csv(self):
        sys.path.insert(0,str(P1))
        try:
            from models.analysis_result import AnalysisRun,FunctionResult,FileResult,AnalysisStatus
            def fake_run(staged,**kw):
                f=staged.files[0];fun=FunctionResult(file=f.display_path,function='f',ccn=1,language='C',engine='FAKE_NOT_AST',function_id='f',signature='f(void)',configuration='C11')
                return AnalysisRun(kw['project_name'],'source','FAKE_NOT_AST','test',datetime.now(),['C'],1,[FileResult(f.display_path,'C',AnalysisStatus.SUCCESS,1)],[fun])
            module=types.ModuleType('services.project_processor');module.run_source_analysis=fake_run
            with tempfile.TemporaryDirectory() as d:
                p=Path(d);src=p/'f.c';src.write_text('int f(void){return 0;}');j=create_job(p/'runs')
                with patch.dict(sys.modules,{'services.project_processor':module}),patch('services.report_generator.build_workbook',side_effect=AssertionError('eager workbook')),patch('services.report_generator.build_csv',side_effect=AssertionError('eager csv')):
                    m=analyze_job(j,[src],'test',['C'],fast_display=True)
                self.assertTrue(m['fast_display']);self.assertEqual(m['function_count'],1);self.assertIn('phase1_analysis',m['timings_s']);self.assertFalse((j/'phase1_report.xlsx').exists());self.assertFalse((j/'phase1_report.csv').exists());self.assertEqual(verify_job(j),m)
        finally:
            while str(P1) in sys.path:sys.path.remove(str(P1))
