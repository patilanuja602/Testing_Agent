"""Regression tests for the three audit findings in the compilation-database handling.

F-01  several commands for the same source file (different configurations) were silently overwritten
F-02  a command could be applied to the wrong (or an arbitrary one of several) uploaded files
F-03  include directories outside the upload (and CWD-relative ones) were read implicitly

Every expected value is derived by hand from the source text in the test."""
import json
import os
from pathlib import Path

import pytest

from core.complexity import build_config as bc
from models.analysis_result import AnalysisStatus, Language
from services.project_processor import make_build_settings, run_source_analysis
from services.source_upload import UploadedItem, stage_uploads
from tests.helpers import SMALL_LIMITS, make_zip

BOTH = [Language.C, Language.CPP]

# f: base 1; PLATFORM_A adds one if -> 2; PLATFORM_B adds two ifs -> 3
CTRL = (b"int f(int x) {\n#ifdef PLATFORM_A\n    if (x > 1) return 1;\n#endif\n#ifdef PLATFORM_B\n    if (x > 2) return 2;\n"
        b"    if (x > 3) return 3;\n#endif\n    return 0;\n}\n")


def cmd(file, flags, directory="/project/build", **extra):
    return {"directory": directory, "file": file, "arguments": ["clang", *flags, "-c", file], **extra}


def db_bytes(entries):
    return json.dumps(entries).encode()


def staged_project(entries_files):
    return stage_uploads([UploadedItem("p.zip", make_zip(entries_files))], SMALL_LIMITS)


def run_with(files, selection=None, flags=""):
    project = staged_project(files)
    try:
        extra = {"config_selection": selection} if selection is not None else {}      # (v5 has no such parameter)
        return run_source_analysis(project, project_name="P", selected_paths={f.display_path for f in project.files},
                                   selected_languages=BOTH, build_flags=flags, **extra)
    finally:
        project.cleanup()


def load(files, db_name="compile_commands.json"):
    """(CompileDb, {display: real}) for an upload."""
    project = staged_project(files)
    real = {os.path.realpath(str(f.disk_path)): f.display_path for f in project.files}
    db = bc.load_compile_db(project.compile_dbs[0], real)
    by_display = {d: r for r, d in real.items()}
    return db, by_display, project


# =========================================================================================== F-01
def test_F01_A_single_configuration_keeps_the_existing_behaviour():
    run = run_with({"src/controller.c": CTRL, "compile_commands.json": db_bytes([cmd("/project/src/controller.c", ["-DPLATFORM_A"])])})
    assert [(f.function, f.ccn, f.configuration) for f in run.functions] == [("f", 2, "build database")]
    assert not any("different build configurations" in w for w in run.file_results[0].warnings)


TWO_MACROS = [cmd("/project/src/controller.c", ["-DPLATFORM_A", "-I/project/include"], "/project/build/a"),
              cmd("/project/src/controller.c", ["-DPLATFORM_B", "-I/project/include"], "/project/build/b")]


def test_F01_B_two_macro_configurations_are_both_preserved_and_analysed_separately():
    files = {"src/controller.c": CTRL, "include/x.h": b"", "compile_commands.json": db_bytes(TWO_MACROS)}
    db, by_display, project = load(files)
    try:
        entries = db.entries[by_display["src/controller.c"]]
        assert len(entries) == 2 and {e.directory for e in entries} == {"/project/build/a", "/project/build/b"}
        assert [e.arguments[1] for e in entries] == ["-DPLATFORM_A", "-DPLATFORM_B"]          # arguments preserved
        cfgs = db.configs_for(by_display["src/controller.c"])
        assert len(cfgs) == 2 and cfgs[0].config_id != cfgs[1].config_id
    finally:
        project.cleanup()
    run = run_with(files)
    got = sorted((f.ccn, f.configuration.split(" [")[0]) for f in run.functions)
    assert [c for c, _ in got] == [2, 3] and len({lab for _, lab in got}) == 2            # A -> 2, B -> 3, labelled by id
    assert all("-DPLATFORM_" in f.configuration for f in run.functions)


def test_F01_B_configuration_ids_are_stable_between_runs_and_independent_of_the_temporary_upload_path():
    files = {"src/controller.c": CTRL, "include/x.h": b"", "compile_commands.json": db_bytes(TWO_MACROS)}
    ids = []
    for _ in range(2):
        db, by_display, project = load(files)
        ids.append([c.config_id for c in db.configs_for(by_display["src/controller.c"])])
        project.cleanup()
    assert ids[0] == ids[1] and all(i.startswith("cfg-") and len(i) == 12 for i in ids[0])


def test_F01_C_configurations_that_differ_only_in_include_paths_are_kept_independently():
    src = b'#include "cfg.h"\nint g(int x) {\n#ifdef FEAT\n    if (x) return 1;\n#endif\n    return 0;\n}\n'
    files = {"src/g.c": src, "inc_a/cfg.h": b"#define FEAT 1\n", "inc_b/cfg.h": b"/* FEAT not defined */\n",
             "compile_commands.json": db_bytes([cmd("/p/src/g.c", ["-I/p/inc_a"], "/p"), cmd("/p/src/g.c", ["-I/p/inc_b"], "/p")])}
    db, by_display, project = load(files)
    try:
        cfgs = db.configs_for(by_display["src/g.c"])
        assert len(cfgs) == 2 and cfgs[0].config_id != cfgs[1].config_id
        assert cfgs[0].args[0].endswith("inc_a") and cfgs[1].args[0].endswith("inc_b")
    finally:
        project.cleanup()
    run = run_with(files)
    assert sorted(f.ccn for f in run.functions) == [1, 2]                     # inc_a defines FEAT -> 2; inc_b -> 1


def test_F01_D_configurations_differing_in_language_standard_are_not_merged():
    src = b"int s(int x) {\n#if __STDC_VERSION__ >= 201112L\n    if (x) return 1;\n#endif\n    return 0;\n}\n"
    files = {"s.c": src, "compile_commands.json": db_bytes([cmd("/p/s.c", ["-std=c99"], "/p"), cmd("/p/s.c", ["-std=c11"], "/p")])}
    run = run_with(files)
    assert sorted(f.ccn for f in run.functions) == [1, 2]                     # C99: 1; C11: 1 + if = 2
    assert len({f.configuration for f in run.functions}) == 2


def test_F01_D_configurations_differing_only_in_target_options_stay_two_configurations():
    files = {"t.c": b"int t(int a) { return a ? 1 : 0; }\n",
             "compile_commands.json": db_bytes([cmd("/p/t.c", ["--target=arm-none-eabi"], "/p"), cmd("/p/t.c", ["-mcpu=cortex-m4"], "/p")])}
    db, by_display, project = load(files)
    try:
        cfgs = db.configs_for(by_display["t.c"])
        assert len(cfgs) == 2 and cfgs[0].config_id != cfgs[1].config_id        # target options are not applied, but they distinguish
        assert all(c.toolchain for c in cfgs)                                    # and are reported as not reproduced
    finally:
        project.cleanup()


def test_F01_E_exact_duplicates_are_merged_deliberately_with_their_positions_counted():
    e = cmd("/p/s.c", ["-DX=1"], "/p", output="s.o")
    files = {"s.c": b"int s(int x) { return x ? 1 : 0; }\n", "compile_commands.json": db_bytes([e, dict(e), dict(e)])}
    db, by_display, project = load(files)
    try:
        entries = db.entries[by_display["s.c"]]
        assert len(entries) == 1 and entries[0].count == 3 and entries[0].indices == [0, 1, 2] and db.duplicates_merged == 2
        assert len(db.configs_for(by_display["s.c"])) == 1
    finally:
        project.cleanup()
    run = run_with(files)
    assert [(f.function, f.configuration) for f in run.functions] == [("s", "build database")]     # one configuration: unchanged label


def test_F01_E_commands_that_differ_only_in_output_or_directory_are_not_discarded():
    files = {"s.c": b"int s(int x) { return x ? 1 : 0; }\n",
             "compile_commands.json": db_bytes([cmd("/p/s.c", ["-DX=1", "-o", "a/s.o"], "/p", output="a/s.o"),
                                                cmd("/p/s.c", ["-DX=1", "-o", "b/s.o"], "/p", output="b/s.o"),
                                                cmd("/p/s.c", ["-DX=1"], "/q", output="")])}
    db, by_display, project = load(files)
    try:
        entries = db.entries[by_display["s.c"]]
        assert len(entries) == 3 and db.duplicates_merged == 0                  # all three kept with their metadata
        assert {e.output for e in entries} == {"a/s.o", "b/s.o", ""} and {e.directory for e in entries} == {"/p", "/q"}
        cfgs = db.configs_for(by_display["s.c"])
        assert len(cfgs) == 1 and len(cfgs[0].entries) == 3                      # the same parser-relevant flags: one analysis
    finally:
        project.cleanup()
    run = run_with(files)
    assert len(run.functions) == 1 and run.file_results[0].status is AnalysisStatus.SUCCESS   # info, not a warning
    assert any("3 matched to 1 uploaded file(s) in 1 configuration(s)" in n for n in run.notes)


def test_F01_F_selecting_a_configuration_analyses_only_it_and_names_it():
    files = {"src/controller.c": CTRL, "include/x.h": b"", "compile_commands.json": db_bytes(TWO_MACROS)}
    db, by_display, project = load(files)
    cid_b = db.configs_for(by_display["src/controller.c"])[1].config_id
    project.cleanup()
    for chosen in (cid_b, cid_b[:8]):                                             # full id and a unique prefix
        run = run_with(files, selection={"src/controller.c": chosen})
        assert [(f.ccn, cid_b in f.configuration) for f in run.functions] == [(3, True)]
        fr = run.file_results[0]
        assert any("was SELECTED by the user" in w and cid_b in w for w in fr.warnings)
        assert not any("No configuration was selected" in w for w in fr.warnings)


@pytest.mark.parametrize("selection,reason", [({"src/controller.c": "cfg-00000000"}, "does not exist"),
                                              ({"src/controller.c": "cfg-"}, "matches several"),
                                              (None, "No configuration was selected")])
def test_F01_G_missing_unknown_or_ambiguous_selection_never_picks_one_arbitrarily(selection, reason):
    run = run_with({"src/controller.c": CTRL, "include/x.h": b"", "compile_commands.json": db_bytes(TWO_MACROS)}, selection=selection)
    assert sorted(f.ccn for f in run.functions) == [2, 3]                           # both analysed
    warn = " ".join(run.file_results[0].warnings)
    assert reason in warn and "analysed separately" in warn and "none of them represents the file" in warn or "nothing was chosen arbitrarily" in warn
    assert run.file_results[0].status is AnalysisStatus.WARNING


# =========================================================================================== F-02
MAIN = b"int m(int x) {\n#ifdef USE_A\n    if (x) return 1;\n#endif\n    return 0;\n}\n"


def test_F02_ambiguous_trailing_path_is_not_guessed():
    entry = {"directory": "/project", "file": "src/main.c", "arguments": ["cc", "-DUSE_A", "-c", "src/main.c"]}
    files = {"module_a/src/main.c": MAIN, "module_b/src/main.c": MAIN, "compile_commands.json": db_bytes([entry])}
    db, by_display, project = load(files)
    try:
        assert db.entries == {} and len(db.ambiguous) == 1
        assert db.ambiguous[0][1] == ["module_a/src/main.c", "module_b/src/main.c"]
    finally:
        project.cleanup()
    run = run_with(files)
    assert not any(f.configuration.startswith("build database") for f in run.functions)       # no flags applied to either
    for fr in run.file_results:
        assert any("ambiguous" in w and "NO flags" in w for w in fr.warnings), fr.warnings
    assert any("ambiguous between" in n for n in run.notes)


def test_F02_relative_source_is_resolved_with_the_directory_field():
    entry = {"directory": "/project/module_b", "file": "src/main.c", "arguments": ["cc", "-DUSE_A", "-c", "src/main.c"]}
    files = {"module_a/src/main.c": MAIN, "module_b/src/main.c": MAIN, "compile_commands.json": db_bytes([entry])}
    run = run_with(files)
    by = {(f.file, f.configuration) for f in run.functions}
    assert ("module_b/src/main.c", "build database") in by                       # unique after resolving /project/module_b/src/main.c
    assert not any(f.file == "module_a/src/main.c" and f.configuration == "build database" for f in run.functions)
    assert [f.ccn for f in run.functions if f.configuration == "build database"] == [2]


@pytest.mark.parametrize("file,directory", [("/p/build/../module_a/./src/main.c", "/p/build"),
                                            ("../module_a/src/main.c", "/p/build"),
                                            ("C:\\P\\Module_A\\src\\main.c", "C:\\P\\build"),
                                            ("c:/p/MODULE_A/src/main.c", "")])
def test_F02_paths_are_normalised_dot_segments_backslashes_and_windows_case(file, directory):
    entry = {"directory": directory, "file": file, "arguments": ["cc", "-DUSE_A", "-c"]}
    files = {"module_a/src/main.c": MAIN, "module_b/src/main.c": MAIN, "compile_commands.json": db_bytes([entry])}
    db, by_display, project = load(files)
    try:
        assert list(db.entries) == [by_display["module_a/src/main.c"]] and not db.ambiguous, (db.unmatched, db.ambiguous)
    finally:
        project.cleanup()


def test_F02_the_most_specific_unique_match_wins_over_a_shorter_common_suffix():
    files = {"release/module_a/src/main.c": MAIN, "release/module_b/src/main.c": MAIN,
             "compile_commands.json": db_bytes([cmd("/p/module_a/src/main.c", ["-DUSE_A"], "/p")])}
    db, by_display, project = load(files)
    try:
        assert list(db.entries) == [by_display["release/module_a/src/main.c"]]          # 3 trailing components beat 2
        assert next(iter(db.entries.values()))[0].match == "suffix"
    finally:
        project.cleanup()


def test_F02_a_bare_file_name_match_is_not_enough():
    files = {"src/x.c": b"int x(void){return 0;}\n", "compile_commands.json": db_bytes([cmd("/p/other/dir/x.c", ["-DA"], "/p")])}
    db, _, project = load(files)
    try:
        assert db.entries == {} and any("only the file name 'x.c' matches" in u for u in db.unmatched)
    finally:
        project.cleanup()


def test_F02_an_uploaded_file_at_the_root_still_matches_a_deeper_original_path():
    files = {"main.c": MAIN, "compile_commands.json": db_bytes([cmd("/p/src/main.c", ["-DUSE_A"], "/p")])}
    db, by_display, project = load(files)
    try:
        assert list(db.entries) == [by_display["main.c"]]
    finally:
        project.cleanup()


def test_F02_root_mapping_from_unambiguous_matches_is_applied_exactly_to_other_commands():
    files = {"module_a/src/main.c": MAIN, "module_b/src/main.c": MAIN, "module_b/src/util.c": b"int u(void){return 0;}\n",
             "compile_commands.json": db_bytes([cmd("/p/module_a/src/main.c", ["-DUSE_A"], "/p"),
                                                cmd("/p/module_b/src/main.c", ["-DOTHER"], "/p"),
                                                cmd("/p/module_b/src/util.c", ["-DOTHER"], "/p")])}
    db, by_display, project = load(files)
    try:
        assert {k: v[0].match for k, v in db.entries.items()} == {by_display["module_a/src/main.c"]: "root-map",
                                                                  by_display["module_b/src/main.c"]: "root-map",
                                                                  by_display["module_b/src/util.c"]: "root-map"}
        assert db.entries[by_display["module_a/src/main.c"]][0].arguments[1] == "-DUSE_A"
        assert db.entries[by_display["module_b/src/main.c"]][0].arguments[1] == "-DOTHER"
    finally:
        project.cleanup()


def test_normalize_path_unit():
    n = bc.normalize_path
    assert n("src/../a/./b.c", "/p/q") == "/p/q/a/b.c"
    assert n("C:\\Proj\\x.c") == "c:/Proj/x.c" and n("/a//b/../c") == "/a/c"
    assert n("rel.c", "") is None and n("rel.c", "also/relative") is None             # never resolved against the process CWD


# =========================================================================================== F-03
def test_F03_an_include_directory_outside_the_upload_is_not_read_implicitly(tmp_path):
    host = tmp_path / "hostinc"
    host.mkdir()
    (host / "hostonly.h").write_text("#define HOST_ONLY 1\n")
    src = b'#include "hostonly.h"\nint g(int x) {\n#ifdef HOST_ONLY\n    if (x) return 1;\n#endif\n    return 0;\n}\n'
    files = {"g.c": src, "compile_commands.json": db_bytes([cmd("/work/g.c", [f"-I{host}"], "/work")])}
    run = run_with(files)
    f = run.functions[0]
    assert f.ccn is not None and f.ccn == 1                                          # HOST_ONLY stayed undefined
    fr = run.file_results[0]
    assert any("outside the upload" in w and "never read implicitly" in w and "(not used)" in w for w in fr.warnings)
    assert any("not found" in w for w in fr.warnings) and f.analysis_status is AnalysisStatus.WARNING


def test_F03_relative_include_without_a_usable_directory_is_never_resolved_against_the_process_cwd(tmp_path, monkeypatch):
    (tmp_path / "marker").mkdir()
    (tmp_path / "marker" / "hdr.h").write_text("#define FROM_CWD 1\n")
    monkeypatch.chdir(tmp_path)
    src = b'#include "hdr.h"\nint h(int x) {\n#ifdef FROM_CWD\n    if (x) return 1;\n#endif\n    return 0;\n}\n'
    for directory in ("", "relative/dir"):
        entry = {"file": "h.c", "arguments": ["cc", "-Imarker", "-c", "h.c"]}
        if directory:
            entry["directory"] = directory
        run = run_with({"h.c": src, "compile_commands.json": db_bytes([entry])})
        assert run.functions[0].ccn == 1
        assert any("cannot be resolved" in w and "(not used)" in w for w in run.file_results[0].warnings)


def test_F03_system_include_directories_of_this_machine_are_still_accepted():
    if not os.path.isdir("/usr/include"):
        pytest.skip("no /usr/include on this platform")
    files = {"s.c": b"int s(void){return 0;}\n", "compile_commands.json": db_bytes([cmd("/p/s.c", ["-I/usr/include"], "/p")])}
    db, by_display, project = load(files)
    try:
        cfg = db.configs_for(by_display["s.c"])[0]
        assert "-I/usr/include" in cfg.args and not any("(not used)" in n for n in cfg.notes)
    finally:
        project.cleanup()


def test_F03_an_explicitly_allowed_external_root_is_used(tmp_path, monkeypatch):
    allowed = tmp_path / "company_headers"
    allowed.mkdir()
    (allowed / "plat.h").write_text("#define PLAT 1\n")
    monkeypatch.setenv("UTP_ALLOWED_INCLUDE_ROOTS", str(tmp_path))
    src = b'#include "plat.h"\nint p(int x) {\n#ifdef PLAT\n    if (x) return 1;\n#endif\n    return 0;\n}\n'
    run = run_with({"p.c": src, "compile_commands.json": db_bytes([cmd("/w/p.c", [f"-I{allowed}"], "/w")])})
    assert run.functions[0].ccn == 2 and not any("(not used)" in w for w in run.file_results[0].warnings)


def test_F03_dot_dot_cannot_escape_the_original_root_to_an_unrelated_directory():
    files = {"src/s.c": b"int s(void){return 0;}\n", "include/a.h": b"",
             "compile_commands.json": db_bytes([cmd("/p/src/s.c", ["-I/p/include/../../etc", "-I../include"], "/p/src")])}
    db, by_display, project = load(files)
    try:
        cfg = db.configs_for(by_display["src/s.c"])[0]
        assert not any(a.endswith("etc") or a == "-I/etc" for a in cfg.args)
        assert any("/etc" in n and "(not used)" in n for n in cfg.notes)
        assert any(a.startswith("-I") and a.endswith("include") and "/p/" not in a for a in cfg.args)   # the legitimate relative one maps
    finally:
        project.cleanup()


def test_F03_directory_below_the_root_but_missing_from_the_upload_is_reported_not_silently_dropped():
    files = {"src/s.c": b"int s(void){return 0;}\n",
             "compile_commands.json": db_bytes([cmd("/p/src/s.c", ["-I/p/generated"], "/p")])}
    run = run_with(files)
    assert any("-I/p/generated" in w and "not part of the upload" in w and "(not used)" in w for w in run.file_results[0].warnings)


def test_F03_windows_style_include_paths_map_into_the_upload():
    files = {"src/s.c": b"int s(void){return 0;}\n", "include/a.h": b"",
             "compile_commands.json": db_bytes([{"directory": "C:\\Proj\\build", "file": "C:\\Proj\\src\\s.c",
                                                 "arguments": ["cl", "-IC:\\PROJ\\include", "-c", "C:\\Proj\\src\\s.c"]}])}
    db, by_display, project = load(files)
    try:
        cfg = db.configs_for(by_display["src/s.c"])[0]
        assert any(a.startswith("-I") and a.endswith("include") for a in cfg.args), cfg.notes
    finally:
        project.cleanup()


def test_source_argument_in_the_command_is_not_reported_as_an_ignored_flag():
    files = {"src/s.c": b"int s(void){return 0;}\n",
             "compile_commands.json": db_bytes([cmd("/project/src/s.c", ["-DX"], "/project")])}
    run = run_with(files)
    assert not any("ignored build flag /project/src/s.c" in w for w in run.file_results[0].warnings)


# =========================================================================================== completion: assignment, archives, containment
def run_with_assignment(files, assignments, selection=None):
    project = staged_project(files)
    try:
        return run_source_analysis(project, project_name="P", selected_paths={f.display_path for f in project.files},
                                   selected_languages=BOTH, command_assignments=assignments)
    finally:
        project.cleanup()


def two_archives():
    """Two uploaded archives with the same layout: display paths are prefixed with the archive name."""
    entry = {"directory": "/p", "file": "/p/src/main.c", "arguments": ["cc", "-DUSE_A", "-c", "src/main.c"]}
    items = [UploadedItem("one.zip", make_zip({"src/main.c": MAIN})), UploadedItem("two.zip", make_zip({"src/main.c": MAIN})),
             UploadedItem("compile_commands.json", db_bytes([entry]))]
    return stage_uploads(items, SMALL_LIMITS)


def test_identical_layouts_from_several_uploaded_archives_are_ambiguous_until_the_tester_assigns_the_command():
    project = two_archives()
    try:
        real = {os.path.realpath(str(f.disk_path)): f.display_path for f in project.files}
        assert sorted(real.values()) == ["one/src/main.c", "two/src/main.c"]
        db = bc.load_compile_db(project.compile_dbs[0], real)
        assert db.entries == {} and db.ambiguous == [("/p/src/main.c", ["one/src/main.c", "two/src/main.c"])]
        db2 = bc.load_compile_db(project.compile_dbs[0], real, assignments={"/p/src/main.c": "two/src/main.c"})
        assert [real[r] for r in db2.entries] == ["two/src/main.c"] and db2.ambiguous == [] and db2.assigned == [("/p/src/main.c", "two/src/main.c")]
        assert db2.entries[next(iter(db2.entries))][0].match == "suffix"
    finally:
        project.cleanup()


def test_assigned_command_changes_the_result_of_exactly_that_file_and_is_reported():
    project = two_archives()
    try:
        run = run_source_analysis(project, project_name="P", selected_paths={f.display_path for f in project.files},
                                  selected_languages=BOTH, command_assignments={"/p/src/main.c": "one/src/main.c"})
    finally:
        project.cleanup()
    cfg = {(f.file, f.configuration) for f in run.functions}
    assert ("one/src/main.c", "build database") in cfg and not any(f == "two/src/main.c" and c == "build database" for f, c in cfg)
    assert any("ASSIGNED by the user to one/src/main.c" in n for n in run.notes)
    assert [f.ccn for f in run.functions if f.configuration == "build database"] == [2]


def test_assignment_to_a_file_that_is_not_a_candidate_is_ignored_and_reported_never_applied():
    project = two_archives()
    try:
        real = {os.path.realpath(str(f.disk_path)): f.display_path for f in project.files}
        db = bc.load_compile_db(project.compile_dbs[0], real, assignments={"/p/src/main.c": "elsewhere/main.c"})
        assert db.entries == {} and len(db.ambiguous) == 1 and any("not one of its candidates" in p for p in db.problems)
    finally:
        project.cleanup()


def test_wrapper_folder_inside_the_uploaded_zip_still_matches_the_original_layout():
    files = {"release_2024/src/main.c": MAIN, "release_2024/include/a.h": b"",
             "compile_commands.json": db_bytes([cmd("/home/dev/proj/src/main.c", ["-DUSE_A", "-I/home/dev/proj/include"], "/home/dev/proj/build")])}
    run = run_with(files)
    f = run.functions[0]
    assert (f.file, f.ccn, f.configuration) == ("release_2024/src/main.c", 2, "build database")
    assert not any("(not used)" in w for w in run.file_results[0].warnings)       # -I mapped into release_2024/include


def test_F03_a_link_inside_the_upload_cannot_lead_outside_it(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    staged_root = tmp_path / "upload"
    (staged_root / "include").mkdir(parents=True)
    (staged_root / "link").symlink_to(outside, target_is_directory=True)
    mapped, why = bc.remap_path("/p/link", "/p", "/p", str(staged_root))
    assert mapped is None and "outside the upload" in why
    ok, _ = bc.remap_path("/p/include", "/p", "/p", str(staged_root))
    assert ok == str(staged_root / "include")
