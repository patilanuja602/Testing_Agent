"""Strict JSON, content identity and bounded I/O; no implicit coercion."""
from __future__ import annotations
import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any

class ContractError(ValueError):
    pass

class Blocked(ContractError):
    pass

MAX_FILE = 64 * 1024 * 1024


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def identity(value: Any) -> str:
    return sha(canonical(value))


def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ContractError(f"duplicate JSON key: {k}")
        result[k] = v
    return result


def nonfinite(value):
    raise ContractError(f"nonfinite JSON number: {value}")


def loads(data: bytes | str):
    try:
        obj = json.loads(data, object_pairs_hook=unique, parse_constant=nonfinite)
        canonical(obj)  # catches overflow-to-infinity and invalid Unicode
        return obj
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ContractError(f"invalid JSON: {exc}") from exc


def read_bytes(path: Path, limit: int = MAX_FILE) -> bytes:
    with path.open("rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ContractError(f"file too large: {path.name}")
    return data


def read_json(path: Path):
    return loads(read_bytes(path))


def write_new(path: Path, obj: Any):
    data = canonical(obj) + b"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def require(ok, msg):
    if not ok:
        raise ContractError(msg)


def obj_keys(obj, required, optional=()):
    require(isinstance(obj, dict), "expected object")
    require(set(required) <= obj.keys(), f"missing fields: {sorted(set(required) - obj.keys())}")
    require(obj.keys() <= set(required) | set(optional), f"unexpected fields: {sorted(obj.keys() - set(required) - set(optional))}")


def string(value, name, max_len=10000):
    require(isinstance(value, str) and 0 < len(value.strip()) <= max_len and len(value) <= max_len, f"invalid {name}")
    return value


def strings(values, name, max_items=128):
    require(isinstance(values, list) and len(values) <= max_items, f"invalid {name}")
    for v in values:
        string(v, name, 1000)
    require(len(values) == len(set(values)), f"duplicate {name}")
    return values


def integer(value, name, low, high):
    require(type(value) is int and low <= value <= high, f"invalid {name}")
    return value


def digest(value, name):
    require(isinstance(value, str) and len(value) == 64 and all(x in "0123456789abcdef" for x in value), f"invalid {name}")
    return value


def confined(root: Path, relative: str) -> Path:
    string(relative, "relative path", 4096)
    p = Path(relative)
    require(not p.is_absolute() and ".." not in p.parts, "unsafe relative path")
    root = root.resolve(strict=True)
    candidate = (root / p).resolve(strict=True)
    require(candidate.is_relative_to(root) and candidate.is_file(), "path escapes approved root or is not a file")
    return candidate


def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()
