"""Bounded one-tick design checks for the pinned synchronous SequenceNode."""
from .common import require, sha

_BODY = "b36b7f338bc9ca37a3511b68aedd9bc706ebc09a959a1a8ab95cae1b49860c83"
_SCENARIOS = {
    "running": ["RUNNING", "SUCCESS"],
    "failure": ["FAILURE", "SUCCESS"],
    "success": ["SUCCESS", "SUCCESS"],
    "empty": [],
    "all_skipped": ["SKIPPED", "SKIPPED"],
    "idle_error": ["IDLE", "SUCCESS"],
}
_STATUSES = {"RUNNING", "FAILURE", "SUCCESS", "SKIPPED", "IDLE"}


def applies(function):
    body = function.get("source_metadata", {}).get("source_body")
    return (function.get("function_id") == "sequence_node.cpp|C++|BT::SequenceNode::tick()"
            and isinstance(body, str) and sha(body.encode()) == _BODY)


def targets():
    return [{"id": "sequence:" + name,
             "description": "Fresh synchronous sequence with mocked child outcomes in order",
             "sequence_child_outcomes": list(outcomes)}
            for name, outcomes in _SCENARIOS.items()]


def instructions():
    return (
        ' For this bounded synchronous design use exactly one tick and two setup entries: '
        'sequence:mode with {"kind":"symbol","value":"fresh_sync"} and sequence:children '
        'with kind="text_list" containing the mocked child statuses in order. The harness starts '
        'with an IDLE receiver and cursor zero; do not assign private or local variables. '
        'Match sequence_child_outcomes if supplied. Assert exactly three observations at step 0: '
        'a symbolic return at target="return" or a symbolic exception at kind="error", target="exception"; '
        'kind="dependency_call", target="sequence:ticked_children", value kind="bytes" containing the '
        'ordered zero-based child indices called; and kind="state", target="sequence:reset_children", '
        'value kind="bool" indicating whether the reset operation was reached. '
        'Report asynchronous or multi-tick behavior as unresolved under this contract.'
    )


def check_case(case, batch):
    setup = {entry["target"]: entry["value"] for entry in case["setup"]}
    require(len(case["setup"]) == 2 and set(setup) == {"sequence:mode", "sequence:children"}
            and setup["sequence:mode"] == {"kind": "symbol", "value": "fresh_sync"},
            "sequence requires an explicit fresh synchronous receiver and ordered mock child outcomes")
    children = setup["sequence:children"]
    require(children["kind"] == "text_list" and len(children["value"]) <= 32
            and all(s in _STATUSES for s in children["value"]), "invalid sequence child outcomes")
    require(len(case["calls"]) == 1, "sequence contract supports one tick only")
    for target in batch:
        if target["id"] in case["target_ids"] and "sequence_child_outcomes" in target:
            require(children["value"] == target["sequence_child_outcomes"],
                    "sequence child outcomes do not match the requested scenario")
    ticked = []
    result_kind, result_target, result = "return", "return", "SUCCESS"
    reset = True
    for i, status in enumerate(children["value"]):
        ticked.append(i)
        if status == "RUNNING":
            result, reset = "RUNNING", False
            break
        if status == "FAILURE":
            result = "FAILURE"
            break
        if status == "IDLE":
            result_kind, result_target, result, reset = "error", "exception", "BT::LogicError", False
            break
    else:
        if all(status == "SKIPPED" for status in children["value"]):
            result = "SKIPPED"
    observed = {(e["kind"], e["target"]): e["value"] for e in case["expected"]}
    required = {
        (result_kind, result_target): {"kind": "symbol", "value": result},
        ("dependency_call", "sequence:ticked_children"): {"kind": "bytes", "value": ticked},
        ("state", "sequence:reset_children"): {"kind": "bool", "value": reset},
    }
    require(observed.keys() == required.keys(), "sequence requires outcome, child-call order and reset assertions")
    hints = {
        "return": ("Inspect the child-status switch and final return. When the loop completes, "
                   "the skipped count determines the return, including the empty sequence."),
        "exception": "The IDLE arm throws LogicError before another child can be called.",
        "sequence:ticked_children": "Trace executeTick calls in index order and stop at early return or throw.",
        "sequence:reset_children": ("This observation means resetChildren() was invoked. "
                                    "Check failure handling and the end-of-loop reset, even with no children."),
    }
    for key, expected in required.items():
        actual = observed[key]
        if actual.get("kind") == "symbol":
            value = actual.get("value")
            if key == ("error", "exception") and value == "LogicError":
                actual = {"kind": "symbol", "value": "BT::LogicError"}
            if key == ("return", "return") and value in {"BT::NodeStatus::" + s for s in _STATUSES}:
                actual = {"kind": "symbol", "value": value.rsplit("::", 1)[-1]}
        require(actual == expected,
                f"sequence assertion contradicts reviewed behavior: {key[1]}; "
                f"submitted {actual.get('value')!r}. {hints[key[1]]}")
