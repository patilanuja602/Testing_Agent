"""Build configuration for the compiler-aware analysis.

Three levels of build knowledge, reported to the user for every file (``basis``):

* ``BUILD_DB``  - flags of this very file taken from a ``compile_commands.json`` (the closest the
  application gets to the real build);
* ``USER_FLAGS`` - one configuration written by the user (``-DNAME=1 -Iinclude -std=c++17``);
* ``UNKNOWN``   - nothing known: the default configuration (no ``-D``) is analysed and, when the file
  contains conditional compilation, a few alternative configurations are explored and reported
  separately.  This is never presented as the result of the real build.

Only flags that influence what the parser sees are used (``-D -U -I -isystem -iquote -idirafter
-include -std= -f[no-]exceptions/rtti/...``).  Everything else (``-o``, ``-c``, warnings, ``-m*``,
``--target``) is ignored and listed, so nothing is dropped silently.  Nothing is executed.
"""
from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

BUILD_DB = "build_db"
USER_FLAGS = "user_flags"
UNKNOWN = "unknown"

# All three bases are analysed with CLANG on the HOST target: flags are applied, but the original compiler's
# predefined macros, keywords, type sizes and ABI are never reproduced (see docs/EMBEDDED_COMPILERS.md).
BASIS_TEXT = {
    BUILD_DB: "compile_commands.json (this file's flags, applied with Clang on the host target)",
    USER_FLAGS: "flags supplied by the user (one configuration, analysed with Clang)",
    UNKNOWN: "unknown build configuration (default configuration, not build-specific)",
}

_WITH_VALUE = {"-I", "-D", "-U", "-isystem", "-iquote", "-idirafter", "-include", "-imacros", "-x"}
_PASS_PREFIX = ("-std=", "-fno-exceptions", "-fexceptions", "-fno-rtti", "-frtti", "-fms-extensions",
                "-fgnu-keywords", "-fno-gnu-keywords", "-fno-operator-names", "-funsigned-char", "-fsigned-char",
                "-fno-char8_t", "-fchar8_t", "-ffreestanding", "-fpermissive", "-fno-builtin", "-fshort-wchar")
_PATH_FLAGS = ("-I", "-isystem", "-iquote", "-idirafter", "-include", "-imacros")
# Flags that select a TARGET or CPU model.  From a compile_commands.json they are never translated (their meaning is
# specific to the original compiler); in the user's flag box they are passed to Clang as an explicit user decision.
_TARGET_PREFIX = ("--target=", "-target", "-march=", "-mcpu=", "-mtune=", "-mfloat-abi=", "-mfpu=", "-mthumb", "-marm",
                  "-mbig-endian", "-mlittle-endian", "-mabi=")
_FOREIGN_FLAG_PREFIX = ("-cpu", "-bsp", "-arch", "--target", "-target", "-m")
COSMETIC_FLAG = re.compile(r"^(-O\w?|-g\w*|-W.*|-w|-pipe|-pedantic.*|-M\w*|-save-temps|-f(no-)?(omit-frame-pointer|strict-aliasing|common|"
                           r"stack-protector\S*|function-sections|data-sections|ident|asynchronous-unwind-tables|"
                           r"diagnostics-\S+|color-diagnostics|lto|PIC|pic|PIE|pie)|-shared|-static)$")
HOST_COMPILER = re.compile(r"^(gcc|g\+\+|cc|c\+\+|clang|clang\+\+)(-\d+(\.\d+)*)?$")


@dataclass
class ParsedFlags:
    args: List[str] = field(default_factory=list)
    ignored: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


def split_flags(text: str) -> List[str]:
    try:
        return shlex.split(text, comments=False, posix=True)
    except ValueError as exc:
        raise ValueError(f"The compiler flags could not be read: {exc}") from exc


def filter_flags(tokens: Sequence[str], allow_target: bool = False) -> ParsedFlags:
    """Keep the parser-relevant flags; normalise ``-D X`` -> ``-DX`` forms.  ``allow_target``: pass --target/-m*
    (only for flags the USER typed; never for a compile database)."""
    out = ParsedFlags()
    it = iter(list(tokens))
    for tok in it:
        flag = next((f for f in _WITH_VALUE if tok == f), None)
        if flag:
            value = next(it, None)
            if value is None:
                out.errors.append(f"'{tok}' has no value")
                continue
            if flag == "-x":
                out.ignored.append(f"{tok} {value}")
                continue
            out.args.append(f"{flag}{value}")
        elif allow_target and tok.startswith(_TARGET_PREFIX):
            out.args.append(tok)
        elif tok.startswith(("-D", "-U", "-I")) or tok.startswith(("-isystem", "-iquote", "-idirafter", "-include", "-imacros")) \
                or tok.startswith(_PASS_PREFIX):
            out.args.append(tok)
        elif _is_source_word(tok) or (tok.startswith("/") and "/" in tok[1:]):
            continue                                   # the source file argument / an absolute path: not a flag
        elif tok.startswith("-") or tok.startswith("/"):
            if tok in ("-c", "-o", "-MD", "-MMD", "-MP", "-MF", "-MT", "-MQ"):
                if tok in ("-o", "-MF", "-MT", "-MQ"):
                    next(it, None)
                continue
            out.ignored.append(tok)
        # bare words: compiler name or source file -> irrelevant
    return out


def user_flags(text: str) -> ParsedFlags:
    return filter_flags(split_flags(text or ""), allow_target=True)


def toolchain_reasons(compiler: str, tokens: Sequence[str]) -> List[str]:
    """Why the analysis context may differ from the original build's compiler/target.  Empty list only when the
    original compiler looks like host gcc/clang and no target/CPU selecting flag is present.  (Even then Clang's
    predefined macros are not GCC's; the basis text says so.)"""
    reasons: List[str] = []
    base = os.path.basename(compiler or "")
    if base.lower().endswith(".exe"):
        base = base[:-4]
    if compiler and not HOST_COMPILER.match(base):
        reasons.append(f"original compiler '{base}' is not host gcc/clang: its predefined macros, keywords, type sizes and "
                       f"ABI are not reproduced")
    for t in tokens:
        if t.startswith(_FOREIGN_FLAG_PREFIX) and t not in ("-march=native",):
            reasons.append(f"target/CPU flag '{t}' is not translated (Clang models the host target)")
    return list(dict.fromkeys(reasons))


def user_target_reasons(args: Sequence[str]) -> List[str]:
    """User chose a target explicitly: Clang's MODEL of it is used, which is not the user's compiler's model."""
    picked = [a for a in args if a.startswith(_TARGET_PREFIX)]
    if not picked:
        return []
    return [f"target selected by the user ({' '.join(picked[:3])}): Clang's model of that target is used, not your "
            f"compiler's (macros, keywords, type sizes, ABI may differ)"]


# ------------------------------------------------------------------------- compile_commands.json
#
# Data model (Clang JSON Compilation Database, https://clang.llvm.org/docs/JSONCompilationDatabase.html):
#   * a file may appear in SEVERAL command objects (different configurations) -> every command is kept (DbEntry);
#   * parse-equivalent commands (same parser-relevant flags once paths are normalised) form ONE configuration
#     (DbConfig) with a stable id; configurations are never merged with each other;
#   * exact duplicates (same file, directory, arguments, output) are merged on purpose and counted.
#
SOURCE_EXTENSIONS = (".c", ".cc", ".cpp", ".cxx", ".c++", ".cp", ".i", ".ii", ".s")
# Directories outside the upload that may be used (compiler/C-library headers of THIS machine).  Anything else outside
# the upload is never read implicitly; extend with UTP_ALLOWED_INCLUDE_ROOTS (os.pathsep separated).
SYSTEM_INCLUDE_ROOTS = ("/usr/include", "/usr/local/include", "/usr/lib/gcc", "/usr/lib/clang", "/usr/lib/llvm-",
                        "/usr/lib/x86_64-linux-gnu", "/usr/lib/aarch64-linux-gnu", "/usr/lib64/gcc", "/usr/lib/gcc-cross",
                        "/opt/homebrew/opt/llvm", "/Library/Developer/CommandLineTools", "/Applications/Xcode.app")
_DRIVE = re.compile(r"^([A-Za-z]):(?:/|$)")


def _slashes(p: str) -> str:
    return p.replace("\\", "/")


def is_absolute(p: str) -> bool:
    p = _slashes(p)
    return p.startswith("/") or bool(_DRIVE.match(p))


def normalize_path(path: str, directory: str = "") -> Optional[str]:
    """One spelling for every path: forward slashes, ``.``/``..`` resolved, Windows drive letter lower-cased
    (``c:/x``).  A relative path is resolved against ``directory`` (the compilation database's ``directory``
    field); if that is missing or not absolute the path cannot be resolved and None is returned - it is NEVER
    resolved against this process's working directory."""
    p, d = _slashes(path.strip()), _slashes(directory.strip())
    if not p:
        return None
    if not is_absolute(p):
        if not d or not is_absolute(d):
            return None
        p = d.rstrip("/") + "/" + p
    drive = ""
    m = _DRIVE.match(p)
    if m:
        drive, p = m.group(1).lower() + ":", p[2:] or "/"
    p = posixpath.normpath(p)
    if p.startswith("//"):
        p = p[1:]
    return drive + p


def _components(norm: str) -> Tuple[str, ...]:
    return tuple(c for c in norm.split("/") if c)


def _windowsish(norm: str) -> bool:
    return bool(_DRIVE.match(norm))


def _fold(comps: Sequence[str], fold: bool) -> Tuple[str, ...]:
    return tuple(c.casefold() for c in comps) if fold else tuple(comps)


def _common_suffix_len(a: Sequence[str], b: Sequence[str]) -> int:
    n = 0
    while n < len(a) and n < len(b) and a[-1 - n] == b[-1 - n]:
        n += 1
    return n


def _digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=True).encode("utf-8")).hexdigest()


@dataclass
class DbEntry:
    """One command object of the database (identity-preserving: nothing is overwritten)."""
    index: int                      # position of the (first) command object in the JSON array
    file: str                       # normalised path of the source as written in the database
    directory: str                  # working directory of the command (original, normalised when absolute)
    arguments: List[str]            # the full original argument vector
    output: str                     # -o / "output"
    flags: ParsedFlags              # parser-relevant flags (original paths)
    compiler: str = ""
    toolchain: List[str] = field(default_factory=list)
    orig_root: str = ""             # original build root that corresponds to staged_root
    staged_root: str = ""
    match: str = ""                 # how the staged file was found: "root-map" | "suffix"
    indices: List[int] = field(default_factory=list)       # all JSON positions of identical commands
    count: int = 1

    @property
    def entry_id(self) -> str:
        return "ent-" + _digest([self.file, self.directory, self.arguments, self.output])[:8]


@dataclass
class DbConfig:
    """One build configuration of one source file: the unit that is analysed.  ``config_id`` is derived from the
    original, normalised parser-relevant flags only (no temporary upload paths), so it is stable between runs."""
    config_id: str
    args: List[str]                 # flags with paths mapped into the upload
    notes: List[str]
    entries: List[DbEntry]
    toolchain: List[str]
    summary: str

    @property
    def label(self) -> str:
        return f"build database {self.config_id} [{self.summary}]"


@dataclass
class CompileDb:
    entries: Dict[str, List[DbEntry]] = field(default_factory=dict)   # real staged path -> ALL its commands
    unmatched: List[str] = field(default_factory=list)                 # commands without a staged file (with the reason)
    ambiguous: List[Tuple[str, List[str]]] = field(default_factory=list)   # (source in the database, candidate uploaded files)
    assigned: List[Tuple[str, str]] = field(default_factory=list)          # (source in the database, file the TESTER assigned it to)
    source_name: str = "compile_commands.json"
    problems: List[str] = field(default_factory=list)
    commands_read: int = 0
    duplicates_merged: int = 0
    _configs: Dict[str, List[DbConfig]] = field(default_factory=dict, repr=False)

    def ambiguity_notes(self, display: str) -> List[str]:
        return [f"compile_commands.json entry '{orig}' could belong to this file or to "
                f"{', '.join(c for c in cands if c != display) or 'another uploaded file'}: it is ambiguous, so NO flags from it were "
                f"applied to any of them" for orig, cands in self.ambiguous if display in cands]

    def configs_for(self, real_path: str) -> List[DbConfig]:
        """The distinct configurations of a staged file, in order of first appearance."""
        if real_path in self._configs:
            return self._configs[real_path]
        groups: Dict[str, DbConfig] = {}
        for entry in self.entries.get(real_path, []):
            args, notes, canon = _map_args(entry)
            cid = "cfg-" + _digest(canon)[:8]
            cfg = groups.get(cid)
            if cfg is None:
                cfg = groups[cid] = DbConfig(cid, args, list(notes), [], [], _summary(canon))
            cfg.entries.append(entry)
            cfg.toolchain = list(dict.fromkeys([*cfg.toolchain, *entry.toolchain]))
        self._configs[real_path] = list(groups.values())
        return self._configs[real_path]


def _summary(canon: Sequence[str]) -> str:
    keep = [a for a in canon if a.startswith(("-D", "-U", "-std=", "--target", "-m", "-f"))]
    text = " ".join(keep) if keep else "no -D/-U/-std flags"
    return text if len(text) <= 70 else text[:67] + "..."


def _map_args(entry: DbEntry) -> Tuple[List[str], List[str], List[str]]:
    """(args with paths mapped into the upload, notes for what could not be mapped, canonical args for the identity)."""
    args: List[str] = []
    canon: List[str] = []
    notes: List[str] = [f"ignored build flag {f}" for f in entry.flags.ignored if not COSMETIC_FLAG.match(f)][:6]
    # Target/CPU options are not applied (see docs/EMBEDDED_COMPILERS.md) but they still DISTINGUISH configurations: two
    # commands that differ only in them are two configurations, never merged.
    canon.extend(t for t in entry.arguments[1:] if t.startswith(_FOREIGN_FLAG_PREFIX))
    for a in entry.flags.args:
        flag = next((f for f in _PATH_FLAGS if a.startswith(f)), None)
        if not flag:
            args.append(a)
            canon.append(a)
            continue
        path = a[len(flag):]
        norm = normalize_path(path, entry.directory)
        canon.append(f"{flag}{norm if norm else path}")
        mapped, why = remap_path(path, entry.directory, entry.orig_root, entry.staged_root)
        if mapped is None:
            notes.append(f"{flag}{path}: {why} (not used)")
        else:
            args.append(f"{flag}{mapped}")
    return args, notes, canon


def _allowed_external_roots() -> List[str]:
    extra = [p for p in os.environ.get("UTP_ALLOWED_INCLUDE_ROOTS", "").split(os.pathsep) if p]
    return [*SYSTEM_INCLUDE_ROOTS, *[_slashes(p).rstrip("/") for p in extra]]


def remap_path(path: str, directory: str, orig_root: str, staged_root: str) -> Tuple[Optional[str], str]:
    """Map an include path of the ORIGINAL build into the upload.  Returns (path or None, reason when None).

    * relative paths are resolved against the entry's ``directory`` only (never this process's CWD);
    * a path below the original build root maps to the same place below the staged root (and must exist there);
    * a path outside the upload is used ONLY if it is a recognised system include location of this machine that exists
      (``SYSTEM_INCLUDE_ROOTS`` or ``UTP_ALLOWED_INCLUDE_ROOTS``).  Any other directory - even one that happens to exist
      here - is never read implicitly."""
    norm = normalize_path(path, directory)
    if norm is None:
        return None, "relative path and the entry has no usable 'directory', so it cannot be resolved"
    fold = _windowsish(norm)
    root = normalize_path(orig_root, "") if orig_root else None
    if root:
        pc, rc = _fold(_components(norm), fold), _fold(_components(root), fold)
        if pc[:len(rc)] == rc:
            rest = _components(norm)[len(rc):]
            mapped = os.path.join(staged_root, *rest) if rest else staged_root
            if os.path.exists(mapped):
                real_root = os.path.realpath(staged_root)
                if not (os.path.realpath(mapped) + os.sep).startswith(real_root.rstrip(os.sep) + os.sep):
                    return None, "resolves (through a link) to a place outside the upload"
                return mapped, ""
            return None, "directory is below the original build root but is not part of the upload"
    if not fold:
        for allowed in _allowed_external_roots():
            if (norm == allowed or norm.startswith(allowed.rstrip("/") + "/") or
                    (allowed.endswith("-") and norm.startswith(allowed))) and os.path.exists(norm):
                return norm, ""
    if not fold and os.path.exists(norm):
        return None, "directory is outside the upload and not a recognised system include directory; it exists on the analysis " \
                     "machine but local files are never read implicitly (add it to UTP_ALLOWED_INCLUDE_ROOTS to allow it)"
    return None, "directory is not part of the upload"


def _root_of(comps: Sequence[str], n: int, windows: bool) -> str:
    """Original build root = the source path without its last ``n`` components ('' when nothing is left)."""
    head = list(comps[:len(comps) - n])
    if not head:
        return ""
    return "/".join(head) if windows else "/" + "/".join(head)


def _is_source_word(tok: str) -> bool:
    return not tok.startswith("-") and tok.lower().endswith(SOURCE_EXTENSIONS)


def load_compile_db(db_path: Path, staged: Dict[str, str], *, max_entries: int = 200000,
                    assignments: Optional[Dict[str, str]] = None) -> CompileDb:
    """``staged``: real path -> display path of every staged source file.

    Matching of a command to an uploaded file is deterministic and refuses to guess:
      1. the source path is normalised (relative paths use the command's ``directory``);
      2. unambiguous matches in which the whole uploaded path is a trailing part of the original path vote for the
         mapping *original build root -> staged root*; the dominant mapping is then applied EXACTLY to every command below
         that root (this resolves e.g. several modules that all contain ``src/main.c``);
      3. otherwise the longest common trailing path decides - but only if exactly ONE uploaded file has it and the match is
         more than a bare file name; ties are reported as ambiguous and NO flags are applied to any candidate;
      4. a command without a match is listed with the reason, never forced onto a file;
      5. an ambiguous command is applied ONLY if the tester assigned it: ``assignments`` maps the source path as written in
         the database to the display path of one of its candidates (an assignment to a non-candidate is ignored and reported)."""
    db = CompileDb(source_name=db_path.name)
    assignments = dict(assignments or {})
    try:
        data = json.loads(db_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError) as exc:
        db.problems.append(f"compile_commands.json could not be read ({type(exc).__name__}); ignored")
        return db
    if not isinstance(data, list):
        db.problems.append("compile_commands.json is not a list of entries; ignored")
        return db
    staged_comps = {real: _components(_slashes(display)) for real, display in staged.items()}
    staged_real_parts = {real: Path(real).parts for real in staged}

    records = []
    for index, item in enumerate(data[:max_entries]):
        if not isinstance(item, dict) or "file" not in item:
            continue
        db.commands_read += 1
        directory = str(item.get("directory", "") or "")
        file_raw = str(item["file"])
        norm = normalize_path(file_raw, directory)
        ndir = normalize_path(directory, "") if directory else ""
        if isinstance(item.get("arguments"), list):
            toks = [str(t) for t in item["arguments"]]
        else:
            try:
                toks = shlex.split(str(item.get("command", "")))
            except ValueError:
                db.problems.append(f"{file_raw}: command could not be split; ignored")
                continue
        output = str(item.get("output", "") or "")
        if not output and "-o" in toks and toks.index("-o") + 1 < len(toks):
            output = toks[toks.index("-o") + 1]
        shown = norm or _slashes(file_raw)
        comps = _components(shown) if norm else _components(posixpath.normpath(_slashes(file_raw)))
        records.append(dict(index=index, shown=shown, norm=norm, comps=comps, dir=ndir or directory, toks=toks, output=output))

    def score(rec):
        fold = _windowsish(rec["shown"])
        oc = _fold(rec["comps"], fold)
        best, best_n, cands = None, 0, []
        for real, sc in staged_comps.items():
            n = _common_suffix_len(oc, _fold(sc, fold))
            if n > best_n:
                best_n, cands = n, [real]
            elif n == best_n and n > 0:
                cands.append(real)
        return best_n, cands

    # pass 1: strong unique matches vote for original-root -> staged-root
    votes: Dict[Tuple[str, str], int] = {}
    for rec in records:
        n, cands = score(rec)
        if len(cands) == 1 and n == len(staged_comps[cands[0]]) and rec["norm"]:
            real = cands[0]
            orig_root = _root_of(rec["comps"], n, bool(_windowsish(rec["norm"])))
            staged_root = str(Path(*staged_real_parts[real][:len(staged_real_parts[real]) - n]))
            votes[(orig_root, staged_root)] = votes.get((orig_root, staged_root), 0) + 1
    mapping: Dict[str, str] = {}
    by_root: Dict[str, List[Tuple[str, int]]] = {}
    for (oroot, sroot), n in votes.items():
        by_root.setdefault(oroot, []).append((sroot, n))
    for oroot, lst in by_root.items():
        lst.sort(key=lambda t: -t[1])
        if len(lst) == 1 or lst[0][1] > lst[1][1]:
            mapping[oroot] = lst[0][0]
        else:
            db.problems.append(f"original build root '{oroot}' maps to several uploaded locations with equal evidence; "
                               f"it is not used to resolve paths")
    staged_set = set(staged)
    seen: Dict[str, DbEntry] = {}
    for rec in records:
        resolved = None
        if rec["norm"] and mapping:
            fold = _windowsish(rec["norm"])
            for oroot, sroot in sorted(mapping.items(), key=lambda kv: -len(kv[0])):
                rnorm = normalize_path(oroot, "") if oroot else None
                if not rnorm:
                    continue
                rc, pc = _fold(_components(rnorm), fold), _fold(_components(rec["norm"]), fold)
                if pc[:len(rc)] == rc and len(pc) > len(rc):
                    cand = os.path.join(sroot, *_components(rec["norm"])[len(rc):])
                    if cand in staged_set:
                        resolved = (cand, oroot, sroot, "root-map")
                        break
        if resolved is None:
            n, cands = score(rec)
            shown = rec["shown"]
            if n == 0:
                db.unmatched.append(f"{shown} (no uploaded file has this name)")
                continue
            if len(cands) > 1:
                names = sorted(staged[c] for c in cands)
                wanted = assignments.get(shown)
                chosen = [c for c in cands if staged[c] == wanted] if wanted else []
                if len(chosen) == 1:
                    cands = chosen
                    db.assigned.append((shown, staged[chosen[0]]))
                else:
                    if wanted:
                        db.problems.append(f"'{shown}' was assigned to '{wanted}', which is not one of its candidates "
                                           f"({', '.join(names)}); the command stays unapplied")
                    if (shown, names) not in db.ambiguous:
                        db.ambiguous.append((shown, names))
                    continue
            real = cands[0]
            if n < 2 and n < len(staged_comps[real]):
                db.unmatched.append(f"{shown} (only the file name '{rec['comps'][-1]}' matches {staged[real]}; not enough to be sure)")
                continue
            oroot = _root_of(rec["comps"], n, bool(rec["norm"] and _windowsish(rec["norm"]))) if rec["norm"] else ""
            parts = staged_real_parts[real]
            sroot = str(Path(*parts[:len(parts) - n])) if len(parts) > n else ""
            resolved = (real, oroot, sroot, "suffix")
        real, oroot, sroot, how = resolved
        toks = rec["toks"]
        flags = filter_flags(toks)
        compiler = toks[0] if toks and not toks[0].startswith("-") and not _is_source_word(toks[0]) else ""
        entry = DbEntry(index=rec["index"], file=rec["shown"], directory=rec["dir"], arguments=toks, output=rec["output"],
                        flags=flags, compiler=compiler, toolchain=toolchain_reasons(compiler, toks[1:] if compiler else toks),
                        orig_root=oroot, staged_root=sroot, match=how, indices=[rec["index"]])
        key = real + "|" + entry.entry_id
        if key in seen:                                    # exact duplicate: merged ON PURPOSE, counted, positions kept
            seen[key].count += 1
            seen[key].indices.append(rec["index"])
            db.duplicates_merged += 1
            continue
        seen[key] = entry
        db.entries.setdefault(real, []).append(entry)
    return db


# ------------------------------------------------------------------------- settings
@dataclass
class BuildSettings:
    user_flags: List[str] = field(default_factory=list)
    user_ignored: List[str] = field(default_factory=list)
    compile_db: Optional[CompileDb] = None
    explore_configurations: bool = True
    # ambiguous compile_commands source (as written there) -> display path of the uploaded file the TESTER chose for it
    command_assignments: Dict[str, str] = field(default_factory=dict)
    # display path of a source file -> chosen compile_commands configuration id (or unique prefix). Files without an
    # entry are analysed under EVERY configuration of the database, separately.
    config_selection: Dict[str, str] = field(default_factory=dict)
    max_macros: int = 6

    @property
    def has_user_flags(self) -> bool:
        return bool(self.user_flags)
