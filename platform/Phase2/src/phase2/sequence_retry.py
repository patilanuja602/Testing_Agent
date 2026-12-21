"""Replay the six pinned trial scenarios and optionally retry only the three failed behaviors."""
import argparse
from collections import defaultdict
from pathlib import Path

from .cli import load_config
from .common import loads, read_json, require, sha, write_new, ContractError
from .context import make_messages
from .contracts import validate_response
from .model import LocalLlama
from .sequence_contract import applies, targets
from .store import verify_export

_RETRY = ("sequence:success", "sequence:empty", "sequence:all_skipped")


def replay(run, source):
    verify_export(run)
    rows = [r for r in run["results"] if r["selection"] == "selected"
            and applies(r.get("source_snapshot", {}).get("function", {}))]
    require(len(rows) == 1, "expected one selected pinned SequenceNode result")
    row = rows[0]
    ctx = row["source_snapshot"]
    meta = ctx["function"]["source_metadata"]
    require(sha(source) == meta["file_sha256"] and meta["source_body"].encode() in source,
            "source file differs from the recorded SequenceNode input")
    lookup = {t["id"]: t for t in targets()}
    results = defaultdict(list)
    for attempt in row["attempts"]:
        ids = attempt.get("target_ids", [])
        response = attempt.get("response", {})
        if len(ids) != 1 or ids[0] not in lookup or response.get("finish_reason") != "stop":
            continue
        require(not attempt.get("supplied_ids"), "this replay expects the exploratory no-RAG sequence run")
        try:
            accepted, errors, questions = validate_response(loads(response["text"]), ctx, [lookup[ids[0]]], [], 2)
        except ContractError as exc:
            accepted, errors, questions = [], [{"error": str(exc)}], []
        results[ids[0]].append({"accepted": accepted, "errors": errors, "questions": questions})
    require(set(results) == set(lookup), "recorded run lacks a completed response for one or more scenarios")
    return ctx, lookup, dict(results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("run", "source", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--model-config", type=Path, help="Optional actual local model configuration for three retries")
    args = parser.parse_args()
    require(not args.output.exists(), "use a fresh output file")
    ctx, lookup, saved = replay(read_json(args.run), args.source.read_bytes())
    # Preserve the offline replay separately even if loading the model or a retry fails.
    write_new(args.output, {"status": "OFFLINE_REPLAY_DESIGN_CHECK_ONLY", "scenarios": saved})
    if not args.model_config:
        return
    cfg = load_config(args.model_config)["model"]
    require(cfg["backend"] == "llama.cpp", "real local inference configuration required")
    gguf = Path(cfg["gguf_path"])
    require(gguf.is_absolute(), "use an absolute verified model path")
    model = LocalLlama(cfg["url"], cfg["alias"], gguf, cfg["gguf_sha256"],
                       cfg["context_size"], cfg["max_output"], cfg["timeout"],
                       cfg["seed"], max_cases=1)
    for target in _RETRY:
        if any(a["accepted"] for a in saved[target]):
            continue
        feedback = list(dict.fromkeys(e["error"] for a in saved[target] for e in a["errors"]))[:6]
        batch = [lookup[target]]
        messages = make_messages(ctx, batch, [], feedback, 1, focused=True)
        dest = args.output.with_name(args.output.stem + "_" + target.split(":")[1] + ".json")
        require(not dest.exists(), "use a new retry output")
        record = {"status": "LIVE_RETRY_DESIGN_CHECK_ONLY", "target": target, "feedback": feedback}
        try:
            response = model.generate(messages)
        except ContractError as exc:
            record["error"] = str(exc)
            write_new(dest, record)
            # Never send another request to a potentially busy slot.
            return
        record["raw_response"] = response
        try:
            require(response["finish_reason"] == "stop", "generation incomplete or truncated")
            accepted, errors, questions = validate_response(loads(response["text"]), ctx, batch, [], 1)
            record.update(accepted=accepted, errors=errors, questions=questions)
        except ContractError as exc:
            record["error"] = str(exc)
        write_new(dest, record)


if __name__ == "__main__":
    main()
