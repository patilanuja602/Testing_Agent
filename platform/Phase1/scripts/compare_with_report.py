#!/usr/bin/env python3
"""Compare this application's complexity values with an EXISTING tool's Excel report for the same source.

    python scripts/compare_with_report.py REPORT.xlsx SOURCES.zip [--sheet NAME] [--flags "-DX=1 -Iinc"] [--csv out.csv]

* The report is read with the application's own importer (header detection + column mapping suggestion; check the printed mapping).
* The sources are analysed exactly as in the UI (same engine, same build handling; add --flags or put compile_commands.json in the ZIP).
* Rows are matched by (file basename, function name, start line when the report has it).  Nothing is forced to match: every
  difference is listed with the engine's own notes/warnings (macro contributions, withheld values, configuration-dependence) as the
  first hint of WHY.  Classify the remaining ones with docs/CONVENTION_COMPARISON.md.
* Exit status 0 always: this is a measuring tool, not a gate.
"""
import argparse
import csv
import os
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from models.analysis_result import Language  # noqa: E402
from services import excel_importer as xi  # noqa: E402
from services.project_processor import run_source_analysis  # noqa: E402
from services.source_upload import UploadedItem, stage_uploads  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("report")
    ap.add_argument("sources")
    ap.add_argument("--sheet")
    ap.add_argument("--flags", default="")
    ap.add_argument("--csv")
    a = ap.parse_args()

    data = Path(a.report).read_bytes()
    sheets = xi.read_sheet_names(data)
    sheet = a.sheet or sheets[0]
    raw = xi.read_raw_sheet(data, sheet)
    det = xi.detect_header_row(raw)
    df = xi.apply_header(raw, det.row_index)
    mapping = xi.suggest_mapping(df)
    print(f"report sheet '{sheet}', header row {det.row_index}, mapping: {mapping}")
    imported = xi.import_records(df, mapping, sheet=sheet, source_name=Path(a.report).name).results

    limits = config.get_limits() if hasattr(config, "get_limits") else config.load_limits()
    project = stage_uploads([UploadedItem(Path(a.sources).name, Path(a.sources).read_bytes())], limits)
    run = run_source_analysis(project, project_name="compare", selected_paths={f.display_path for f in project.files},
                              selected_languages=[Language.C, Language.CPP], build_flags=a.flags)
    project.cleanup()

    def key(path, name):
        return (PurePosixPath(str(path or "").replace("\\", "/")).name.lower(), str(name or "").split("(")[0].strip())

    mine = {}
    for f in run.functions:
        mine.setdefault(key(f.file, f.function), []).append(f)
    rows, matched, same = [], 0, 0
    for r in imported:
        cands = mine.get(key(r.file, r.function), [])
        if r.start_line is not None and len(cands) > 1:
            cands = [c for c in cands if c.start_line == r.start_line] or cands
        if not cands:
            rows.append((r.file, r.function, r.ccn, "", "NOT FOUND in this analysis", ""))
            continue
        matched += 1
        for c in cands:
            equal = (c.ccn == r.ccn)
            same += equal
            why = "; ".join([*c.warnings, *c.notes])[:400]
            rows.append((r.file, r.function, r.ccn, c.ccn if c.ccn is not None else "withheld",
                         "same" if equal else "DIFFERENT", why))
    reported = {key(r.file, r.function) for r in imported}
    for k, fs in mine.items():
        if k not in reported:
            rows.append((k[0], k[1], "", fs[0].ccn, "NOT IN REPORT", "; ".join(fs[0].notes)[:200]))
    print(f"\nreport rows: {len(imported)}   matched: {matched}   identical values: {same}   different: {sum(1 for x in rows if x[4] == 'DIFFERENT')}"
          f"   not found: {sum(1 for x in rows if x[4].startswith('NOT FOUND'))}   not in report: {sum(1 for x in rows if x[4] == 'NOT IN REPORT')}")
    for x in rows:
        if x[4] != "same":
            print(f"  {x[4]:26} {x[0]}::{x[1]}  report={x[2]}  here={x[3]}  {x[5]}")
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["file", "function", "report_ccn", "this_ccn", "result", "engine_notes_and_warnings"])
            w.writerows(rows)
        print("written", a.csv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
