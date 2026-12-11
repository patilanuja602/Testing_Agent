"""The embedded demo project shipped with the application (sample_projects/embedded_demo.zip), analysed through
the real upload/staging path. Expected values are hand-derived from the source (derivation in the comments)."""
from pathlib import Path

import pytest

from models.analysis_result import AnalysisStatus, Language
from services.project_processor import run_source_analysis
from services.source_upload import UploadedItem, stage_uploads
from tests.helpers import SMALL_LIMITS
from tests.oracle_cfg import GCC, cfg_numbers

DEMO = Path(__file__).resolve().parents[1] / "sample_projects" / "embedded_demo.zip"

# (file, function, start, end, ccn, derivation)
EXPECTED = [
    ("src/filter.cpp", "MovingAverage::MovingAverage", 6, 6, 2, "1 + ?: in the member-initialiser list"),
    ("src/filter.cpp", "MovingAverage::push", 8, 18, 3, "1 + if (line 10) + range-for (line 14)"),
    ("src/filter.cpp", "clamp", 25, 29, 3, "1 + if + if"),
    ("src/uart_driver.c", "uart_init", 10, 15, 2, "1 + if"),
    ("src/uart_driver.c", "uart_send", 17, 30, 8,
     "1 + if(||: 2) + if(busy) + for + if(&&,&&: 3) = 1 + [if, ||] + [if] + [for] + [if, &&, &&] = 8"),
    ("src/uart_driver.c", "uart_parse_frame", 32, 54, 10,
     "1 + for + case 0,1,2 + if(0x7E) + if(0x01||0x02): if,|| + else-if + if(0x7E in case 2) = 1+1+3+1+2+1+1 = 10"),
]


@pytest.fixture(scope="module")
def run():
    project = stage_uploads([UploadedItem("embedded_demo.zip", DEMO.read_bytes())], SMALL_LIMITS)
    try:
        yield run_source_analysis(project, project_name="demo", selected_paths={f.display_path for f in project.files},
                                  selected_languages=[Language.C, Language.CPP])
    finally:
        project.cleanup()


def test_demo_inventory_locations_and_ccn_match_the_hand_derivation(run):
    got = sorted((f.file, f.function, f.start_line, f.end_line, f.ccn) for f in run.functions)
    assert got == sorted(e[:5] for e in EXPECTED)


def test_demo_files_are_analysed_cleanly_and_not_called_exact_without_a_build(run):
    assert {r.path: r.status for r in run.file_results} == {"src/filter.cpp": AnalysisStatus.SUCCESS,
                                                             "src/uart_driver.c": AnalysisStatus.SUCCESS}
    assert all("unknown build configuration" in r.build_basis for r in run.file_results)
    assert all(not f.warnings for f in run.functions) and not run.errors


@pytest.mark.skipif(not GCC, reason="gcc not installed")
def test_demo_c_functions_equal_mccabe_on_gcc_cfg(tmp_path):
    import zipfile
    with zipfile.ZipFile(DEMO) as zf:
        src = tmp_path / "uart_driver.c"
        src.write_bytes(zf.read(next(n for n in zf.namelist() if n.endswith("uart_driver.c"))))
    cfg = cfg_numbers(src)
    for file, name, _s, _e, ccn, _why in EXPECTED:
        if file.endswith(".c"):
            assert cfg[name] == ccn, name
