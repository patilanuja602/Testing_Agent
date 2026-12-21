"""Optional data-driven multi-tick setup constructor and executor for Phase 2."""
from __future__ import annotations
import json
import subprocess
import tempfile
from pathlib import Path

_ALLOWED_STATUSES = {"RUNNING", "SUCCESS", "FAILURE", "SKIPPED"}


def construct_setup(scenario: dict) -> dict:
    """Read a scenario object, validate child IDs, tick order, and allowed statuses, and emit harness setup."""
    if not isinstance(scenario, dict):
        raise ValueError("Scenario must be a JSON object")
    for req in ("setup_id", "children", "ticks"):
        if req not in scenario:
            raise ValueError(f"Scenario missing required key: {req}")

    setup_id = scenario["setup_id"]
    children = scenario["children"]
    ticks = scenario["ticks"]

    if not isinstance(setup_id, str) or not setup_id:
        raise ValueError("setup_id must be a non-empty string")
    if not isinstance(children, list) or not children or not all(isinstance(c, str) and c for c in children):
        raise ValueError("children must be a non-empty list of non-empty strings")
    if len(set(children)) != len(children):
        raise ValueError("children identifiers must be unique")
    if not isinstance(ticks, list) or not ticks:
        raise ValueError("ticks must be a non-empty list")

    child_set = set(children)
    matrix = []
    for idx, entry in enumerate(ticks, start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"ticks[{idx - 1}] must be an object")
        if entry.get("tick") != idx:
            raise ValueError(f"Expected sequential tick={idx}, got {entry.get('tick')!r}")
        outcomes = entry.get("outcomes")
        if not isinstance(outcomes, dict) or set(outcomes.keys()) != child_set:
            raise ValueError(f"Tick {idx} outcomes must match declared children {children}")
        row = []
        for cid in children:
            st = outcomes[cid]
            if st not in _ALLOWED_STATUSES:
                raise ValueError(f"Tick {idx} child {cid!r} has disallowed status {st!r}")
            row.append(st)
        matrix.append(row)

    return {
        "setup_id": setup_id,
        "origin": "SYSTEM_CONSTRUCTED",
        "children": children,
        "ticks": matrix,
    }


def _resolve(base_dir: Path, raw_path: str) -> Path:
    p = Path(raw_path)
    return p if p.is_absolute() else (base_dir / p).resolve()


def _run_adapter(adapter_bin: Path, setup: dict) -> dict:
    ticks = setup["ticks"]
    line = f"{setup['setup_id']} {len(ticks)} {len(ticks[0])} {' '.join(ticks[0] + ticks[1])}\n"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as tf:
        tf.write(line)
        temp_path = Path(tf.name)
    try:
        proc = subprocess.run([str(adapter_bin), str(temp_path)], capture_output=True, text=True, check=True)
    finally:
        temp_path.unlink(missing_ok=True)
    return json.loads(proc.stdout.strip())


def _evaluate_reference(obs: dict, exp: dict, target_child_idx: int | None) -> dict:
    outcomes = {}
    all_ok = True
    for t_key, exp_tick in exp.items():
        obs_tick = obs.get(t_key, {})
        ret_ok = obs_tick.get("return") == exp_tick.get("return")
        ticked_ok = obs_tick.get("ticked") == exp_tick.get("ticked")
        statuses_ok = obs_tick.get("child_statuses") == exp_tick.get("child_statuses")
        halts_ok = obs_tick.get("halt_counts") == exp_tick.get("halt_counts")
        tick_ok = ret_ok and ticked_ok and statuses_ok and halts_ok
        all_ok = all_ok and tick_ok
        t_res = {
            "passed": tick_ok,
            "return_ok": ret_ok,
            "ticked_ok": ticked_ok,
            "child_statuses_ok": statuses_ok,
            "halt_counts_ok": halts_ok,
        }
        if target_child_idx is not None:
            t_res["target_child_status_ok"] = (
                obs_tick.get("child_statuses", [None] * (target_child_idx + 1))[target_child_idx]
                == exp_tick.get("child_statuses", [None] * (target_child_idx + 1))[target_child_idx]
            )
            t_res["target_child_halt_count_ok"] = (
                obs_tick.get("halt_counts", [None] * (target_child_idx + 1))[target_child_idx]
                == exp_tick.get("halt_counts", [None] * (target_child_idx + 1))[target_child_idx]
            )
        outcomes[t_key] = t_res
    return {"passed": all_ok, "per_tick": outcomes}


def run_multi_tick_if_supported(function_id: str, manifest_path: Path) -> tuple[bool, dict]:
    """Run data-driven multi-tick setup if function_id has scenario, adapter, and reference in manifest."""
    m_path = Path(manifest_path).resolve(strict=True)
    manifest = json.loads(m_path.read_text(encoding="utf-8"))
    entries = manifest.get("functions", {})
    entry = entries.get(function_id)
    if not isinstance(entry, dict):
        return False, {"multi_tick_status": "UNSUPPORTED_NO_COMPATIBLE_ADAPTER"}

    base_dir = m_path.parent
    scenario_p = _resolve(base_dir, entry["scenario"])
    reference_p = _resolve(base_dir, entry["reference"])
    adapter_p = _resolve(base_dir, entry["adapter"])
    if not (scenario_p.is_file() and reference_p.is_file() and adapter_p.is_file()):
        return False, {"multi_tick_status": "UNSUPPORTED_NO_COMPATIBLE_ADAPTER"}

    scenario = json.loads(scenario_p.read_text(encoding="utf-8"))
    reference = json.loads(reference_p.read_text(encoding="utf-8"))
    setup = construct_setup(scenario)
    obs = _run_adapter(adapter_p, setup)
    target_idx = entry.get("target_child_idx")
    assertions = _evaluate_reference(obs, reference["expected"], target_idx)

    return True, {
        "origin": "SYSTEM_CONSTRUCTED",
        "multi_tick_status": "EXECUTED",
        "scenario_path": str(scenario_p),
        "reference_path": str(reference_p),
        "adapter_path": str(adapter_p),
        "setup": setup,
        "per_tick_observations": {k: obs[k] for k in sorted(obs) if k.startswith("tick")},
        "assertion_outcomes": assertions,
        "passed": assertions["passed"],
    }
