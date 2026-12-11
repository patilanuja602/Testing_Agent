#!/usr/bin/env python3
"""Deterministic golden complexity snapshot generator and comparator."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple


def _collect_snapshot(repo: Path) -> Dict[str, Any]:
    sys.path.insert(0, str(repo))
    from core.complexity import BuildSettings, ComplexityEngine
    from core.complexity.build_config import load_compile_db
    from core.threshold_manager import apply_threshold
    from models.analysis_result import Language, StagedFile, ThresholdConfig

    engine = ComplexityEngine()
    cfg = ThresholdConfig(1)
    records: List[Dict[str, Any]] = []
    files_seen: set[str] = set()
    configs_seen: set[str] = set()

    def _record(suite: str, rel_file: str, funcs) -> None:
        files_seen.add(f"{suite}:{rel_file}")
        for fn in apply_threshold(funcs, cfg):
            configs_seen.add(fn.configuration or "")
            records.append({
                "suite": suite,
                "file": rel_file,
                "function": fn.function,
                "signature": fn.signature,
                "kind": fn.kind,
                "function_id": fn.function_id,
                "language": fn.language,
                "start_line": fn.start_line,
                "end_line": fn.end_line,
                "ccn": fn.ccn,
                "withheld": fn.ccn is None,
                "analysis_status": fn.analysis_status.value,
                "warnings": list(fn.warnings),
                "notes": list(fn.notes),
                "configuration": fn.configuration,
                "threshold_status": fn.threshold_status.value,
            })

    # 1. Verification corpus (pinned -UUTP_NEVER_DEFINED, no exploration)
    corpus_cases: List[Tuple[str, Language, List[str]]] = [
        ("tests/corpus/c/core.c", Language.C, ["-UUTP_NEVER_DEFINED"]),
        ("tests/corpus/cpp/core.cpp", Language.CPP, ["-UUTP_NEVER_DEFINED"]),
        ("tests/corpus/cpp/exceptions.cpp", Language.CPP, []),
    ]
    for rel, lang, flags in corpus_cases:
        p = repo / rel
        sf = StagedFile(rel, p, lang, size=p.stat().st_size)
        engine.begin_project([sf], [sf], BuildSettings(user_flags=flags, explore_configurations=False))
        _, funcs = engine.analyze_file(p, rel, lang)
        _record("corpus", rel, funcs)

    # 2. C and C++ fixtures (with configuration exploration)
    for lang, sub in ((Language.C, "tests/fixtures/c"), (Language.CPP, "tests/fixtures/cpp")):
        for p in sorted((repo / sub).glob("*")):
            if p.is_file():
                rel = str(p.relative_to(repo))
                sf = StagedFile(rel, p, lang, size=p.stat().st_size)
                engine.begin_project([sf], [sf], BuildSettings())
                _, funcs = engine.analyze_file(p, rel, lang)
                _record("fixtures", rel, funcs)

    # 3. Embedded demo project (staged together)
    demo_files = [
        ("sample_projects/embedded_demo/src/uart_driver.c", Language.C),
        ("sample_projects/embedded_demo/src/filter.cpp", Language.CPP),
    ]
    staged_demo = [
        StagedFile(rel, repo / rel, lang, size=(repo / rel).stat().st_size)
        for rel, lang in demo_files
    ]
    engine.begin_project(staged_demo, staged_demo, BuildSettings())
    for sf in staged_demo:
        _, funcs = engine.analyze_file(sf.disk_path, sf.display_path, sf.language)
        _record("embedded_demo", sf.display_path, funcs)

    # 4. Multi-configuration compile_commands.json case
    cfg_src = repo / "tests/fixtures/c/config_variants.c"
    if cfg_src.exists():
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "compile_commands.json"
            db_path.write_text(json.dumps([
                {"directory": "/proj", "file": "/proj/config_variants.c", "command": "gcc -DFEA_A=1 -c config_variants.c"},
                {"directory": "/proj", "file": "/proj/config_variants.c", "command": "gcc -DFEA_B=1 -c config_variants.c"},
            ]), encoding="utf-8")
            rel = "tests/fixtures/c/config_variants.c"
            sf = StagedFile(rel, cfg_src, Language.C, size=cfg_src.stat().st_size)
            db = load_compile_db(db_path, {str(cfg_src.resolve()): rel})
            engine.begin_project([sf], [sf], BuildSettings(compile_db=db))
            _, funcs = engine.analyze_file(cfg_src, rel, Language.C)
            _record("compile_db", rel, funcs)

    records.sort(key=lambda r: (
        r["suite"], r["file"], r["function_id"] or "", r["configuration"] or "",
        r["start_line"] or 0, r["end_line"] or 0,
    ))
    return {
        "metadata": {
            "python_version": sys.version.split()[0],
            "engine_version": engine.version,
            "file_count": len(files_seen),
            "function_count": len(records),
            "withheld_count": sum(1 for r in records if r["withheld"]),
            "configuration_count": len(configs_seen),
        },
        "records": records,
    }


def _compare(baseline: Dict[str, Any], current: Dict[str, Any]) -> List[str]:
    diffs: List[str] = []
    b_recs = baseline["records"]
    c_recs = current["records"]
    if len(b_recs) != len(c_recs):
        diffs.append(f"Record count mismatch: baseline={len(b_recs)} current={len(c_recs)}")

    def key_fn(r: Dict[str, Any]) -> Tuple:
        return (r["suite"], r["file"], r["function_id"], r["configuration"], r["start_line"])

    b_map = {key_fn(r): r for r in b_recs}
    c_map = {key_fn(r): r for r in c_recs}

    for k in sorted(set(b_map) - set(c_map)):
        diffs.append(f"MISSING in current: {k}")
    for k in sorted(set(c_map) - set(b_map)):
        diffs.append(f"EXTRA in current: {k}")

    fields = ("function", "signature", "kind", "function_id", "language", "start_line", "end_line",
              "ccn", "withheld", "analysis_status", "warnings", "notes", "configuration", "threshold_status")
    for k in sorted(set(b_map) & set(c_map)):
        br, cr = b_map[k], c_map[k]
        for f in fields:
            if br[f] != cr[f]:
                diffs.append(f"DIFF {k} [{f}]: baseline={br[f]!r} current={cr[f]!r}")
    return diffs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--generate", type=Path)
    ap.add_argument("--compare", type=Path)
    args = ap.parse_args()

    snap = _collect_snapshot(args.repo.resolve())
    if args.generate:
        args.generate.write_text(json.dumps(snap, indent=2, sort_keys=False) + "\n", encoding="utf-8")
        print("Generated:", args.generate)
        print("Metadata:", json.dumps(snap["metadata"]))
        return 0
    if args.compare:
        baseline = json.loads(args.compare.read_text(encoding="utf-8"))
        diffs = _compare(baseline, snap)
        if diffs:
            print(f"COMPARISON FAILED: {len(diffs)} difference(s):")
            for d in diffs[:50]:
                print(" -", d)
            return 1
        print(f"COMPARISON OK: 0 differences across {len(snap['records'])} function records.")
        return 0
    ap.error("Specify --generate <out.json> or --compare <baseline.json>")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
