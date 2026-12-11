"""Reversible factoring of repeated bookkeeping in the legacy prompt projection.

Never used for source verification, target planning, retrieval, or validation.
Only fields explicitly eligible for factoring are removed from individual records.
A default applies to existing objects at that exact path; explicit values override it.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from .common import canonical, loads, require

_ADMIN = frozenset({
    "function_id", "configuration", "availability", "origin", "reason",
    "macro_provenance", "exclusion_reason", "case_range", "ccn_status",
    "resolution_status", "ownership", "storage_class",
})
_FLAGS = frozenset({"used_in_condition", "counts_as_ccn_decision", "excluded_from_ccn"})

def _objects(value, path=""):
    if isinstance(value, dict):
        yield path, value
        for key, item in value.items():
            yield from _objects(item, path + "." + key if path else key)
    elif isinstance(value, list):
        for item in value:
            yield from _objects(item, path + "[]")

def _eligible(key, value):
    # Do not factor conditions, numeric values, IDs other than the repeated
    # enclosing function_id, parameter names, dependency IDs, or source text.
    # Non-default/positive flags remain explicit. Partial/unknown facts and
    # reasons remain explicit, including non-null macro provenance.
    if key in _ADMIN:
        if value is None:
            return True
        if key in {"function_id", "configuration"}:
            return isinstance(value, str)
        return (key, value) in [
            ("availability", "available"), ("origin", "main_source"),
            ("ccn_status", "counted"), ("resolution_status", "available"),
            ("ownership", "project"), ("storage_class", "NONE"),
        ]
    return value is False and (key in _FLAGS or key.startswith(("is_", "has_", "pointee_")))

def expand_facts(packet):
    facts = deepcopy(packet["facts"])
    for path, obj in _objects(facts):
        for key, value in packet.get("fact_defaults", {}).get(path, {}).items():
            if key not in obj:
                obj[key] = deepcopy(value)
    return {"source_id": packet["source_id"], "facts": facts}

def compact_facts(legacy):
    facts = deepcopy(legacy["facts"])
    groups = defaultdict(list)
    for path, obj in _objects(facts):
        groups[path].append(obj)
    defaults = {}
    for path, objs in sorted(groups.items()):
        if len(objs) < 2:
            continue
        common = set.intersection(*(set(obj) for obj in objs))
        proposed = {}
        for key in sorted(common):
            counts = Counter(canonical(obj[key]) for obj in objs if _eligible(key, obj[key]))
            if not counts:
                continue
            encoded, count = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[0]
            if count < 2 or count * 2 < len(objs):
                continue
            proposed[key] = loads(encoded)
        if not proposed:
            continue
        # Measure exact byte savings for this group, including its default map.
        before = sum(len(canonical(obj)) for obj in objs)
        copies = []
        for obj in objs:
            copies.append({k: v for k, v in obj.items()
                           if k not in proposed or canonical(v) != canonical(proposed[k])})
        after = sum(len(canonical(obj)) for obj in copies) + len(canonical({path: proposed})) + 1
        if after >= before:
            continue
        defaults[path] = proposed
        for obj, new in zip(objs, copies):
            for key in set(obj) - set(new):
                del obj[key]
    packet = {"source_id": legacy["source_id"], "facts": facts, "fact_defaults": defaults}
    # Prove exact equality to the old projected facts, not merely a field count.
    # Keep original representation if factoring ever adds ambiguity or size.
    require(canonical(expand_facts(packet)) == canonical(legacy), "prompt fact factoring changed metadata")
    return packet if defaults and len(canonical(packet)) < len(canonical(legacy)) else deepcopy(legacy)
