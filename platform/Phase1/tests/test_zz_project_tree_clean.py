"""Runs LAST on purpose (file name sorts after every other test module): after the whole suite has executed, no test
may have left Clang analyzer reports (``*.plist``) in the project tree."""
from tests.test_clang_oracle_outputs import ROOT, plists


def test_the_suite_leaves_no_plist_files_in_the_project_tree():
    assert plists() == [], f"stray analyzer output in the project tree: {plists()} (ROOT={ROOT})"
