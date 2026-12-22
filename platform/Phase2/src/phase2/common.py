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
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    digest = hashlib.sha256()
    for part in encoder.iterencode(value):
        digest.update(part.encode("utf-8"))
    return digest.hexdigest()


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


def read_project_json(path: Path, *, record_limit: int = MAX_FILE):
    """Read a project object with a byte limit per field or top-level array item."""
    decoder = json.JSONDecoder(object_pairs_hook=unique, parse_constant=nonfinite)
    with path.open("r", encoding="utf-8", newline="") as stream:
        buffer = ""
        offset = 0

        def refill():
            nonlocal buffer, offset
            chunk = stream.read(min(65536, record_limit))
            buffer = buffer[offset:] + chunk
            offset = 0
            return bool(chunk)

        def peek():
            nonlocal offset
            while True:
                while offset < len(buffer) and buffer[offset] in " \t\r\n":
                    offset += 1
                if offset < len(buffer):
                    return buffer[offset]
                if not refill():
                    return ""

        def take(expected):
            nonlocal offset
            require(peek() == expected, f"invalid JSON in {path.name}: expected {expected!r}")
            offset += 1

        def value():
            nonlocal offset
            require(bool(peek()), f"unexpected end of {path.name}")
            while True:
                try:
                    item, end = decoder.raw_decode(buffer, offset)
                except json.JSONDecodeError:
                    require(len(buffer) - offset < record_limit,
                            f"invalid or oversized JSON record in {path.name}")
                    require(refill(), f"invalid JSON record in {path.name}")
                    continue
                # A number at a chunk boundary may continue in the next chunk.
                if (type(item) in (int, float) and
                        (end == len(buffer) or buffer[end] in "0123456789.eE+-") and
                        len(buffer) - offset < record_limit and refill()):
                    continue
                require(len(buffer[offset:end].encode("utf-8")) <= record_limit,
                        f"JSON record too large in {path.name}")
                canonical(item)
                offset = end
                return item

        def array():
            take("[")
            result = []
            if peek() != "]":
                result.append(value())
                while peek() == ",":
                    take(",")
                    result.append(value())
            take("]")
            return result

        result = {}
        try:
            take("{")
            if peek() != "}":
                while True:
                    require(peek() == '"', f"invalid JSON field in {path.name}")
                    key = value()
                    require(key not in result, f"duplicate JSON key: {key}")
                    take(":")
                    result[key] = array() if peek() == "[" else value()
                    if peek() != ",":
                        break
                    take(",")
            take("}")
            require(not peek(), f"trailing JSON data in {path.name}")
        except (UnicodeError, RecursionError, ValueError) as exc:
            raise ContractError(f"invalid project JSON in {path.name}: {exc}") from exc
        return result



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
