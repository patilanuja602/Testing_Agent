"""Independent oracle: McCabe's cyclomatic number E - N + 2 computed from GCC's own control-flow graph.

``gcc -O0 -fdump-tree-cfg-raw`` writes, per function, the basic blocks (N, from the loop-tree node list)
and each block's successors (E, plus the edge from ENTRY to the first block).  The number is computed by
this module from GCC's output only; the application's analysis is not involved.
"""
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, Optional

GCC = shutil.which("gcc")
GPP = shutil.which("g++")

_FUNC = re.compile(r"^;; Function (.+?) \((\S+?), funcdef_no=")
_NODES = re.compile(r"^;;  nodes: ([\d ]+)")
_SUCCS = re.compile(r"^;; (\d+) succs \{ ?([\d ]*)\}")


def cfg_numbers(source: Path, *, cpp: bool = False, flags=()) -> Dict[str, int]:
    """{mangled/plain symbol: E - N + 2} for every function GCC emits for ``source``."""
    compiler = GPP if cpp else GCC
    if compiler is None:
        raise RuntimeError("gcc/g++ not installed")
    with tempfile.TemporaryDirectory() as d:
        std = ["-std=gnu++20", "-fno-exceptions"] if cpp else ["-std=gnu17"]
        subprocess.run([compiler, "-O0", *std, "-fdump-tree-cfg-raw", *flags, "-c", str(source), "-o", f"{d}/o.o"],
                       check=True, capture_output=True, cwd=d)
        dumps = list(Path(d).glob("*.cfg")) or [p for p in Path(d).iterdir() if p.name.endswith(".cfg")]
        if not dumps:                    # dump is written next to the source by some gcc versions
            dumps = list(source.parent.glob(source.name + ".*.cfg"))
        text = dumps[0].read_text()
        for p in dumps:
            p.unlink()
    out: Dict[str, int] = {}
    symbol: Optional[str] = None
    nodes = 0
    edges = 0
    for line in text.splitlines() + [";; Function END (END, funcdef_no="]:
        m = _FUNC.match(line)
        if m:
            if symbol is not None:
                out[symbol] = (edges + 1) - nodes + 2
            symbol, nodes, edges = m.group(2), 0, 0
            continue
        if symbol is None:
            continue
        n = _NODES.match(line)
        if n and not nodes:
            nodes = len(n.group(1).split())
        s = _SUCCS.match(line)
        if s:
            edges += len(s.group(2).split())
    out.pop("END", None)
    return out
