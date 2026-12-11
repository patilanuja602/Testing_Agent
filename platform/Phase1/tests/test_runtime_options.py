"""Alternative libclang (security review route) and the report-comparison script."""
import os
import subprocess
import sys
from pathlib import Path

import clang.cindex as ci

ROOT = Path(__file__).resolve().parents[1]


def run_py(code, env_extra):
    env = {**os.environ, **env_extra}
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, env=env)


def test_utp_libclang_file_selects_the_library_that_is_used():
    lib = ci.conf.get_filename()
    r = run_py("from core.complexity import ComplexityEngine; print(ComplexityEngine().version)", {"UTP_LIBCLANG_FILE": lib})
    assert r.returncode == 0 and "libclang 18." in r.stdout, r.stderr


def test_a_wrong_libclang_path_is_a_clear_error_not_a_fake_analysis():
    r = run_py("from core.complexity import ComplexityEngine\ntry:\n    ComplexityEngine()\nexcept Exception as e:\n    print(type(e).__name__, str(e)[:120])",
               {"UTP_LIBCLANG_FILE": "/nonexistent/libclang.so"})
    assert "EngineUnavailableError" in r.stdout and "libclang" in r.stdout, (r.stdout, r.stderr)


def test_compare_with_report_script_runs_on_the_bundled_sample_and_reports_every_difference_kind():
    r = subprocess.run([sys.executable, "scripts/compare_with_report.py", "sample_reports/sample_complexity_report.xlsx",
                        "sample_projects/embedded_demo.zip"], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    assert "report rows: 10   matched: 6   identical values: 4   different: 2   not found: 4" in r.stdout
    assert "DIFFERENT" in r.stdout and "NOT FOUND in this analysis" in r.stdout
