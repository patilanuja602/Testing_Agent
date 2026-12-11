"""Second independent oracle: McCabe's E - N + 2 on CLANG'S OWN source-level control-flow graph
(``clang --analyze -Xclang -analyzer-checker=debug.DumpCFG``).  This is the graph a native Clang CFG helper
would use; comparing it with the AST-based engine measures what such a helper could add.  Needs a ``clang`` binary
(not used by the application, only by tests/diagnostics)."""
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, Tuple

CLANG = shutil.which("clang-18") or shutil.which("clang")

_BLOCK = re.compile(r"^\s*\[B(\d+)(?: \((ENTRY|EXIT)\))?\]")
_SUCCS = re.compile(r"^\s*Succs \((\d+)\): (.*)$")
_NAME = re.compile(r"((?:[\w~<>,]+::)*(?:operator\s*(?:\(\)|[^\s(]+(?:\s+\w+)?)|~?[\w<>]+))\s*\(")


def cfg_numbers(source: Path, *, cpp: bool = False, flags=()) -> Dict[str, Tuple[int, int]]:
    """{function name: (all-blocks CCN, reachable-only CCN)}  (E - N + 2 on Clang's CFG).
    all-blocks: every block/edge Clang records (also blocks only reachable through constant-false edges);
    reachable-only: blocks reachable from ENTRY (constant conditions pruned: Clang drops the dead edge, shown as NULL)."""
    if CLANG is None:
        raise RuntimeError("clang not installed")
    std = ["-x", "c++", "-std=gnu++20"] if cpp else ["-x", "c", "-std=gnu17"]
    # `clang --analyze` writes a <source-stem>.plist report into the CURRENT DIRECTORY unless told otherwise. The report is
    # not used here (the CFG dump goes to stderr), so it is directed with an absolute `-o` path into a private temporary
    # directory that is deleted afterwards, also when the subprocess raises. The working directory is deliberately NOT
    # changed: relative flags such as `-Iinclude` or `-include config.h` keep resolving against the caller's directory.
    with tempfile.TemporaryDirectory(prefix="utp_clang_cfg_") as scratch:
        plist = Path(scratch).resolve() / "analysis.plist"
        proc = subprocess.run([CLANG, "--analyze", "-Xclang", "-analyzer-checker=debug.DumpCFG", *std, *flags,
                               "-o", str(plist), str(source)],
                              capture_output=True, text=True)
    out: Dict[str, Tuple[int, int]] = {}
    state = {"name": None, "blocks": {}, "cur": None, "entry": None}

    def flush():
        blocks, entry, name = state["blocks"], state["entry"], state["name"]
        if name is None or not blocks or entry is None:
            return
        all_edges = sum(len(v) for v in blocks.values())
        seen, stack = set(), [entry]
        while stack:
            b = stack.pop()
            if b in seen:
                continue
            seen.add(b)
            stack.extend(d for d in blocks.get(b, []) if d in blocks)
        reach_edges = sum(len([d for d in blocks.get(b, []) if d in blocks]) for b in seen)
        out[name] = (all_edges - len(blocks) + 2, reach_edges - len(seen) + 2)

    for line in proc.stderr.splitlines() + proc.stdout.splitlines():
        if line and not line.startswith((" ", "\t")) and not re.search(r"\b(warning|error|note):", line) \
                and not line.startswith(("Sorry", "Using", "In file", "Preds", "Succs")):
            m = _NAME.search(line)
            if m:
                flush()
                state.update(name=m.group(1).strip(), blocks={}, cur=None, entry=None)
            continue
        m = _BLOCK.match(line)
        if m:
            state["cur"] = int(m.group(1))
            state["blocks"].setdefault(state["cur"], [])
            if m.group(2) == "ENTRY":
                state["entry"] = state["cur"]
            continue
        s = _SUCCS.match(line)
        if s and state["cur"] is not None:
            for tok in s.group(2).split():
                if re.fullmatch(r"B\d+", tok):
                    state["blocks"][state["cur"]].append(int(tok[1:]))
    flush()
    return out
