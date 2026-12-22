"""Build-aware scope report and owning-TU header export regressions."""
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from integration.analyze import analyze_job
from integration.paths import ROOT, create_job
from phase2.common import read_json
from phase2.knowledge import Retriever
from phase2.oracles import OracleRegistry
from phase2.phase1_ingestion import build_selection_from_path
from phase2.preflight import readiness

FIX = ROOT / 'Phase2/examples/synthetic'


def _write_project_zip(dest: Path, files: dict[str, str | bytes]) -> Path:
    with zipfile.ZipFile(dest, 'w') as zf:
        for rel, content in files.items():
            zf.writestr(rel, content)
    return dest


class BuildAwareScopeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cfg = read_json(FIX / 'config.json')

    def _run_preflight(self, job: Path, project: str):
        sel = build_selection_from_path(
            job / 'phase1_export.json', mode='all', allow_warning_candidates=True
        )
        return readiness(
            sel,
            job / 'sources',
            Retriever([]),
            OracleRegistry({'version': '1.0', 'project': project, 'rules': []}, project, []),
            self.cfg,
            fixture=True,
        )

    def test_small_project_cpp_inline_header_and_bundled_dependency(self):
        project = 'SmallScopeProject'
        compile_db = [
            {
                'directory': '/virtual/project',
                'command': '/usr/bin/c++ -std=c++17 -Iinclude -c src/app.cpp',
                'file': 'src/app.cpp',
            }
        ]
        zip_path = _write_project_zip(
            self.root / 'small_project.zip',
            {
                'compile_commands.json': json.dumps(compile_db),
                'src/app.cpp': (
                    '#include "inline_helpers.hpp"\n'
                    '#include "contrib/dep_math.hpp"\n\n'
                    'struct Widget {\n'
                    '    Widget(int v) : val(v) {}\n'
                    '    ~Widget() {}\n'
                    '    int val;\n'
                    '};\n\n'
                    'int compute_sum(int a, int b) {\n'
                    '    Widget w(a);\n'
                    '    return clamp_positive(w.val + b) + dep_helper(1);\n'
                    '}\n'
                ),
                'include/inline_helpers.hpp': (
                    '#pragma once\n'
                    'inline int clamp_positive(int x) {\n'
                    '    return x > 0 ? x : 0;\n'
                    '}\n'
                ),
                'include/orphan_helper.hpp': (
                    '#pragma once\n'
                    'inline int orphan_fn(int x) {\n'
                    '    return x + 42;\n'
                    '}\n'
                ),
                'include/contrib/dep_math.hpp': (
                    '#pragma once\n'
                    'inline int dep_helper(int x) {\n'
                    '    return x * 2;\n'
                    '}\n'
                ),
            },
        )

        # Before: unfiltered path selection including bundled dependency header.
        job_before = create_job(self.root / 'runs_before')
        analyze_job(
            job_before,
            [zip_path],
            project,
            ['C++'],
            paths=[
                'src/app.cpp',
                'include/inline_helpers.hpp',
                'include/orphan_helper.hpp',
                'include/contrib/dep_math.hpp',
            ],
            fast_display=True,
        )
        pre_before = self._run_preflight(job_before, project)
        rows_before = {r['function_id']: r for r in pre_before['rows']}

        # After: one-click build-aware selection (paths=None with compile_commands.json).
        job_after = create_job(self.root / 'runs_after')
        manifest_after = analyze_job(
            job_after,
            [zip_path],
            project,
            ['C++'],
            fast_display=True,
        )
        pre_after = self._run_preflight(job_after, project)
        rows_after = {r['function_id']: r for r in pre_after['rows']}
        scope = read_json(job_after / 'build_scope_report.json')

        self.assertTrue(scope['has_compile_db'])
        self.assertEqual(scope['dependency_only_headers']['total_files'], 1)
        self.assertEqual(scope['dependency_only_headers']['excluded_from_selected_scope_count'], 1)
        self.assertEqual(scope['dependency_only_headers']['exported_definition_count'], 0)
        self.assertEqual(scope['dependency_only_headers']['files'], ['include/contrib/dep_math.hpp'])

        # First-party inline header included by src/app.cpp is analyzed in real build context
        # without standalone fallback; orphan_helper.hpp is reported as outside analyzed scope.
        hdr_records = {r['function_id']: r for r in scope['first_party_header_definitions']['records']}
        inline_fid = 'include/inline_helpers.hpp|C++|clamp_positive(int)'
        orphan_fid = 'include/orphan_helper.hpp|C++|orphan_fn(int)'
        cpp_fid = 'src/app.cpp|C++|compute_sum(int, int)'
        dep_fid = 'include/contrib/dep_math.hpp|C++|dep_helper(int)'
        ctor_fid = 'src/app.cpp|C++|Widget::Widget(int)'
        dtor_fid = 'src/app.cpp|C++|Widget::~Widget()'

        self.assertIn(inline_fid, hdr_records)
        self.assertTrue(hdr_records[inline_fid]['in_real_build_context'])
        self.assertEqual(hdr_records[inline_fid]['scope_status'], 'IN_REAL_BUILD_CONTEXT')
        self.assertIn(orphan_fid, hdr_records)
        self.assertFalse(hdr_records[orphan_fid]['in_real_build_context'])
        self.assertEqual(hdr_records[orphan_fid]['scope_status'], 'STANDALONE_HEADER_FALLBACK')
        self.assertEqual(
            scope['first_party_header_definitions']['standalone_fallback_files'],
            ['include/orphan_helper.hpp'],
        )
        self.assertEqual(manifest_after['build_scope_summary']['dependency_only_excluded'], 1)

        # Matching IDs before and after, plus disappeared dependency ID.
        matched = set(rows_before) & set(rows_after)
        disappeared = set(rows_before) - set(rows_after)
        self.assertIn(cpp_fid, matched)
        self.assertIn(inline_fid, matched)
        self.assertEqual(rows_before[cpp_fid]['state'], 'EVIDENCE_GAPS')
        self.assertEqual(rows_after[cpp_fid]['state'], 'EVIDENCE_GAPS')
        self.assertEqual(rows_before[inline_fid]['state'], 'EVIDENCE_GAPS')
        self.assertEqual(rows_after[inline_fid]['state'], 'EVIDENCE_GAPS')
        self.assertEqual(disappeared, {dep_fid})

        # Constructor and destructor context checks remain intact.
        self.assertEqual(rows_after[ctor_fid]['state'], 'BLOCKED_CONTEXT')
        self.assertIn('special C++ callable requires manual context policy', rows_after[ctor_fid]['reasons'])
        self.assertEqual(rows_after[dtor_fid]['state'], 'BLOCKED_SOURCE_METADATA')
        self.assertIn('REVIEW_RETURN_TYPE', rows_after[dtor_fid]['reasons'])

    def test_genuinely_different_configurations_preserve_review(self):
        project = 'MultiConfigScope'
        compile_db = [
            {
                'directory': '/virtual/project',
                'command': '/usr/bin/c++ -std=c++17 -DMODE_A=1 -Iinclude -c src/a.cpp',
                'file': 'src/a.cpp',
            },
            {
                'directory': '/virtual/project',
                'command': '/usr/bin/c++ -std=c++17 -DMODE_A=2 -Iinclude -c src/b.cpp',
                'file': 'src/b.cpp',
            },
        ]
        zip_path = _write_project_zip(
            self.root / 'multi_cfg.zip',
            {
                'compile_commands.json': json.dumps(compile_db),
                'src/a.cpp': '#include "shared.hpp"\nint use_a() { return shared_fn(1); }\n',
                'src/b.cpp': '#include "shared.hpp"\nint use_b() { return shared_fn(2); }\n',
                'include/shared.hpp': (
                    '#pragma once\n'
                    'inline int shared_fn(int x) {\n'
                    '#if MODE_A == 1\n'
                    '    return x + 1;\n'
                    '#else\n'
                    '    return x > 0 ? x + 2 : 0;\n'
                    '#endif\n'
                    '}\n'
                ),
            },
        )
        job = create_job(self.root / 'runs_multi')
        analyze_job(job, [zip_path], project, ['C++'], fast_display=True)
        sel_strict = build_selection_from_path(
            job / 'phase1_export.json', mode='all', allow_warning_candidates=False
        )
        pre_strict = readiness(
            sel_strict,
            job / 'sources',
            Retriever([]),
            OracleRegistry({'version': '1.0', 'project': project, 'rules': []}, project, []),
            self.cfg,
            fixture=True,
        )
        by_id = {r['function_id']: r for r in pre_strict['rows']}
        cfg_a = 'include/shared.hpp|C++|shared_fn(int)|cfg:build database'
        cfg_b = 'include/shared.hpp|C++|shared_fn(int)|cfg:build database@L2'
        self.assertIn(cfg_a, by_id)
        self.assertIn(cfg_b, by_id)
        self.assertNotEqual(by_id[cfg_a]['ccn'], by_id[cfg_b]['ccn'])
        for fid in (cfg_a, cfg_b):
            self.assertEqual(by_id[fid]['state'], 'BLOCKED_SOURCE_METADATA')
            self.assertIn('ANALYSIS_REVIEW_REQUIRED', by_id[fid]['reasons'])
