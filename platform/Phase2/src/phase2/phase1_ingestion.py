"""M0.1 interim Phase 1 v1.0.0 handoff. No model, RAG or source execution."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

MAX_BYTES = 64 * 1024 * 1024  # Pilot limit; never truncate an oversized report.


class InputError(ValueError):
    pass


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise InputError(f"Non-standard JSON constant: {value}")


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _positive_integer(value: Any) -> bool:
    return type(value) is int and value >= 1


def build_selection(raw: bytes, *, mode: str, threshold: int | None = None, upper_threshold: int | None = None, allow_warning_candidates: bool = False) -> dict[str, Any]:
    """Select source rows; never overwrite, repair or drop Phase 1 facts."""
    if len(raw) > MAX_BYTES:
        raise InputError("Report exceeds pilot size limit; no truncation performed")
    try:
        report = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise InputError("Invalid UTF-8 JSON report") from exc
    try:
        json.dumps(report, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise InputError("Invalid JSON number or Unicode") from exc
    return _select_report(report, hashlib.sha256(raw).hexdigest(), mode=mode,
                          threshold=threshold, upper_threshold=upper_threshold,
                          allow_warning_candidates=allow_warning_candidates)


def build_selection_from_path(path, **policy):
    """Keep the byte contract for standalone inputs and read large project artifacts by record."""
    from .common import file_sha, read_bytes, read_project_json, require
    if path.stat().st_size <= MAX_BYTES:
        return build_selection(read_bytes(path, MAX_BYTES), **policy)
    digest = file_sha(path)
    report = read_project_json(path, record_limit=MAX_BYTES)
    require(file_sha(path) == digest, "Phase 1 report changed while reading")
    return _select_report(report, digest, **policy)


def _select_report(report, digest, *, mode, threshold=None, upper_threshold=None,
                   allow_warning_candidates=False):
    if mode not in {"all", "gt", "ge", "range"}:
        raise InputError("Mode must be all, gt, ge or range")
    if (mode == "all" and threshold is not None) or (mode != "all" and not _positive_integer(threshold)):
        raise InputError("all takes no threshold; gt/ge/range require a positive integer")
    if mode == "range":
        if not _positive_integer(upper_threshold) or upper_threshold < threshold:
            raise InputError("range requires ordered positive lower and upper bounds")
    elif upper_threshold is not None:
        raise InputError("upper threshold is only valid in range mode")
    if not isinstance(report, dict) or report.get("schema_version") != "1.0.0":
        raise InputError("Expected Phase 1 export schema 1.0.0")
    if report.get("origin") != "source":
        raise InputError("Only source-derived Phase 1 exports are supported")
    if not _nonempty(report.get("project_name")):
        raise InputError("Missing project_name")
    functions = report.get("functions")
    if not isinstance(functions, list):
        raise InputError("functions must be an array")
    summary = report.get("summary")
    if not isinstance(summary, dict) or type(summary.get("functions_total")) is not int or summary["functions_total"] != len(functions):
        raise InputError("functions_total does not reconcile with functions")
    if mode == "range":
        values = [f.get("ccn") for f in functions if isinstance(f, dict) and _positive_integer(f.get("ccn"))]
        if not values or threshold < min(values) or upper_threshold > max(values):
            raise InputError("range outside observed complexity bounds")
    seen = set()
    rows = []
    counts = {"selected": 0, "excluded": 0, "unclassified": 0, "ready_for_context": 0, "needs_review": 0}
    for index, function in enumerate(functions):
        if not isinstance(function, dict):
            raise InputError(f"functions[{index}] must be an object")
        fid = function.get("function_id")
        if _nonempty(fid):
            if fid in seen:
                raise InputError(f"Duplicate function_id at row {index}")
            seen.add(fid)
        ccn = function.get("ccn")
        if ccn is not None and not _positive_integer(ccn):
            raise InputError(f"Invalid CCN at row {index}")
        if mode == "all":
            decision = "selected"
        elif ccn is None:
            decision = "unclassified"
        else:
            decision = "selected" if (threshold <= ccn <= upper_threshold if mode == "range" else ccn > threshold if mode == "gt" else ccn >= threshold) else "excluded"
        counts[decision] += 1
        readiness = "not_selected"
        reasons = []
        if decision == "unclassified":
            reasons.append("CCN_UNKNOWN")
        if decision == "selected":
            if isinstance(report.get("details"), dict) and report["details"].get("metadata_stage") == "DEFERRED_PREVIEW":
                reasons.append("SEMANTIC_METADATA_DEFERRED_MATERIALIZE_FIRST")
            if ccn is None:
                reasons.append("CCN_UNKNOWN")
            if not _nonempty(fid):
                reasons.append("FUNCTION_ID_MISSING")
            if function.get("origin") != "source" or function.get("language") not in {"C", "C++"}:
                reasons.append("UNSUPPORTED_FUNCTION_ORIGIN_OR_LANGUAGE")
            for key in ("file", "signature", "configuration"):
                if not _nonempty(function.get(key)):
                    reasons.append(f"MISSING_{key.upper()}")
            if function.get("analysis_status") != "Successful" or function.get("warnings"):
                reasons.append("ANALYSIS_REVIEW_REQUIRED")
            source = function.get("source_metadata")
            if not isinstance(source, dict):
                source = {}
            if source.get("has_body") is not True or source.get("body_availability") != "available" or not _nonempty(source.get("source_body")):
                reasons.append("SOURCE_BODY_UNAVAILABLE")
            sha = source.get("file_sha256")
            if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", sha) or source.get("sha256_availability") != "available":
                reasons.append("SOURCE_HASH_UNAVAILABLE_OR_INVALID")
            for key in ("parameters_info", "branch_facts", "call_dependencies", "variable_dependencies", "type_dependencies"):
                availability = "parameters_availability" if key == "parameters_info" else key + "_availability"
                if not isinstance(function.get(key), list) or function.get(availability) not in {"available", "not_applicable"}:
                    reasons.append(f"REVIEW_{key.upper()}")
            rti = function.get("return_type_info")
            is_cpp_ctor = (
                function.get("language") == "C++"
                and function.get("kind") == "constructor"
                and isinstance(rti, dict)
                and rti.get("availability") == "not_applicable"
            )
            if not isinstance(rti, dict) or (rti.get("availability") != "available" and not is_cpp_ctor):
                reasons.append("REVIEW_RETURN_TYPE")
            variants = function.get("configuration_metadata")
            if not isinstance(variants, dict):
                reasons.append("CONFIGURATION_METADATA_INVALID")
            elif variants:
                # Even a one-key snapshot may contain more than one translation unit.
                # A later explicit variant policy is needed before any LLM dispatch.
                reasons.append("CONFIGURATION_SNAPSHOT_REVIEW_REQUIRED")
            # A compiler warning is not itself a missing fact. Only an explicit
            # exploratory run may dispatch a warning-only row with complete metadata.
            # Retain the original warning and all source/configuration checks.
            warning_only = (allow_warning_candidates and
                            function.get("analysis_status") in {"Successful", "Warning"} and
                            bool(reasons) and set(reasons) <= {"ANALYSIS_REVIEW_REQUIRED"})
            readiness = "ready_for_context" if not reasons or warning_only else "needs_review"
            counts[readiness] += 1
        rows.append({"row_index": index, "function_id": fid, "ccn": ccn, "selection": decision,
                     "readiness": readiness, "reasons": reasons, "phase1_function": function})
    return {"contract_version": "0.1.0-interim", "phase1_schema_version": "1.0.0",
            "phase1_export_sha256": digest, "project_name": report["project_name"],
            "phase1_report_metadata": {k: v for k, v in report.items() if k != "functions"},
            "selection_policy": {"mode": mode, "threshold": threshold, **({"upper_threshold": upper_threshold} if mode == "range" else {})}, "counts": counts, "rows": rows}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--mode", choices=("all", "gt", "ge", "range"), required=True)
    parser.add_argument("--threshold", type=int)
    parser.add_argument("--upper-threshold", type=int)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        with args.report.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        result = build_selection(raw, mode=args.mode, threshold=args.threshold, upper_threshold=args.upper_threshold)
        # Exclusive creation protects existing files, including the input report.
        serialized = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(serialized)
    except (InputError, OSError, ValueError, RecursionError) as exc:
        parser.exit(2, f"Input/selection error: {exc}\n")
    print(json.dumps(result["counts"], sort_keys=True))
    return 0


def filter_selection_by_function_ids(selection, function_ids):
    """Filter a built selection to exact function_id(s) while preserving row indexing and counts."""
    if not function_ids:
        return selection
    wanted = set(function_ids)
    for row in selection["rows"]:
        if row["function_id"] not in wanted and row["selection"] == "selected":
            row["selection"] = "excluded"
            row["reasons"] = list(row.get("reasons", [])) + ["FUNCTION_FILTERED_OUT"]
    selection["counts"] = {
        "selected": sum(r["selection"] == "selected" for r in selection["rows"]),
        "excluded": sum(r["selection"] == "excluded" for r in selection["rows"]),
        "unclassified": sum(r["selection"] == "unclassified" for r in selection["rows"]),
    }
    return selection


if __name__ == "__main__":
    raise SystemExit(main())
