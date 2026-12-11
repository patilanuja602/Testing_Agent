"""Compiler-aware cyclomatic-complexity backend built on libclang (Clang's stable C API).

Why this exists
---------------
The previous backend counted decision *tokens* (a trimmed Lizard).  A token reader cannot know
which ``&&`` is a reference declarator, what a macro expands to, which ``#if`` branch is compiled,
or where a function really starts.  This backend asks the compiler instead:

* the source is preprocessed and parsed by Clang for ONE concrete configuration (defines, include
  paths, language standard), so inactive ``#if`` branches and macro expansions are exactly what the
  compiler sees;
* decisions are counted on the typed AST: ``if``, loops, ``case``, ``catch``, ``?:`` and the
  *semantic* ``&&``/``||`` operator kind reported by Clang (an overloaded ``operator&&`` is a call,
  not a short-circuit; a reference ``&&`` is a type, not an operator);
* every function is delimited by the compiler's own source range.

Counting convention: see ``docs/COUNTING_CONVENTION.md``.

Reliability rule (the reason for the token reconciliation below)
----------------------------------------------------------------
When headers or types are missing, Clang recovers from errors by dropping syntax: a ``for`` loop
whose declaration mentions an unknown type can vanish from the AST without any diagnostic about the
loop itself.  A function with a front-end error inside it is therefore only trusted if every decision
token written in it can be matched to an AST decision.  Otherwise its complexity is WITHHELD
(``None``) and the reason is reported.  A wrong number is worse than no number.

Runs entirely in-process on the local machine; no network, no external service.
"""
from __future__ import annotations

from contextvars import ContextVar
from functools import wraps
import bisect
import ctypes
import glob
import os
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

try:  # pragma: no cover - exercised through ClangUnavailableError tests
    import clang.cindex as ci
    _IMPORT_ERROR: Optional[BaseException] = None
except Exception as exc:  # noqa: BLE001
    ci = None  # type: ignore[assignment]
    _IMPORT_ERROR = exc

BACKEND_NAME = "clang"
# CXBinaryOperatorKind (clang-c/Index.h, LLVM >= 17)
_OP_LAND, _OP_LOR = 20, 21


class ClangUnavailableError(RuntimeError):
    """libclang could not be loaded: the installation is incomplete (``pip install libclang``)."""


# --------------------------------------------------------------------------- runtime
_runtime_ready = False
_runtime_version = ""
_resource_dirs: List[str] = []


def _discover_builtin_include_dirs() -> List[str]:
    """Directories holding the compiler's own headers (``stddef.h``, ``stdarg.h`` ...).

    The ``libclang`` wheel contains the library only, not Clang's resource headers, so they are taken
    from a compiler installed on this machine (found by looking at the file system only; no program
    is started).  ``UTP_CLANG_ISYSTEM`` (os.pathsep separated) overrides the search."""
    override = os.environ.get("UTP_CLANG_ISYSTEM")
    if override:
        return [p for p in override.split(os.pathsep) if p]
    patterns = [
        "/usr/lib/llvm-*/lib/clang/*/include",
        "/usr/lib/clang/*/include",
        "/usr/local/lib/clang/*/include",
        "/usr/lib/gcc/*-linux-gnu/*/include",
        "/usr/lib/gcc/*/*/include",
        "/opt/homebrew/opt/llvm/lib/clang/*/include",
    ]
    for pattern in patterns:
        hits = [p for p in glob.glob(pattern) if os.path.isfile(os.path.join(p, "stddef.h"))]
        if hits:
            hits.sort(key=lambda p: [int(x) if x.isdigit() else 0 for x in re.split(r"\D+", p)], reverse=True)
            return [hits[0]]
    return []


def ensure_runtime() -> str:
    """Load libclang once; returns a version string.  Raises :class:`ClangUnavailableError`."""
    global _runtime_ready, _runtime_version, _resource_dirs
    if _runtime_ready:
        return _runtime_version
    if ci is None:
        raise ClangUnavailableError(
            "The compiler front-end (libclang) could not be loaded: "
            f"{type(_IMPORT_ERROR).__name__}. Install it with 'pip install -r requirements.txt'.")
    try:
        override = os.environ.get("UTP_LIBCLANG_FILE")
        if override:               # use a company-approved libclang instead of the one bundled in the pip wheel
            ci.Config.set_library_file(override)
        index = ci.Index.create()
        probe = index.parse("probe.c", args=["-x", "c"], unsaved_files=[("probe.c", "int p(void){return 0;}")])
        if not any(c.kind == ci.CursorKind.FUNCTION_DECL for c in probe.cursor.get_children()):
            raise RuntimeError("probe parse produced no function")
        _runtime_version = _native_version()
        major = re.search(r"(\d+)\.\d+", _runtime_version)
        if major and int(major.group(1)) < 17:
            raise ClangUnavailableError(
                f"libclang {_runtime_version} is too old: version 17 or newer is required "
                f"(pip install -r requirements.txt installs the tested 18.1.1).")
        _configure_ctypes()
    except ClangUnavailableError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ClangUnavailableError(
            f"The compiler front-end (libclang) failed its self-test ({type(exc).__name__}). "
            "Re-install it with 'pip install --force-reinstall libclang'.") from exc
    _resource_dirs = _discover_builtin_include_dirs()
    _runtime_ready = True
    return _runtime_version


def _native_version() -> str:
    """The version string of the loaded native library (``clang version 18.1.1``)."""
    try:
        class _CXString(ctypes.Structure):
            _fields_ = [("data", ctypes.c_void_p), ("flags", ctypes.c_uint)]
        handle = ctypes.CDLL(ci.conf.get_filename())
        handle.clang_getClangVersion.restype = _CXString
        handle.clang_getCString.argtypes = [_CXString]
        handle.clang_getCString.restype = ctypes.c_char_p
        return handle.clang_getCString(handle.clang_getClangVersion()).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return "clang version unknown"


def runtime_version() -> str:
    ensure_runtime()
    return _runtime_version


def builtin_include_dirs() -> List[str]:
    ensure_runtime()
    return list(_resource_dirs)


class _SourceRangeList(ctypes.Structure):
    _fields_ = [("count", ctypes.c_uint), ("ranges", ctypes.POINTER(ci.SourceRange if ci else ctypes.c_void_p))]


def _configure_ctypes() -> None:
    lib = ci.conf.lib
    lib.clang_getCursorBinaryOperatorKind.argtypes = [ci.Cursor]
    lib.clang_getCursorBinaryOperatorKind.restype = ctypes.c_int
    lib.clang_getSkippedRanges.argtypes = [ci.TranslationUnit, ci.File]
    lib.clang_getSkippedRanges.restype = ctypes.POINTER(_SourceRangeList)
    lib.clang_disposeSourceRangeList.argtypes = [ctypes.POINTER(_SourceRangeList)]
    lib.clang_disposeSourceRangeList.restype = None
    lib.clang_Cursor_Evaluate.argtypes = [ci.Cursor]
    lib.clang_Cursor_Evaluate.restype = ctypes.c_void_p
    lib.clang_EvalResult_getKind.argtypes = [ctypes.c_void_p]
    lib.clang_EvalResult_getKind.restype = ctypes.c_int
    lib.clang_EvalResult_getAsLongLong.argtypes = [ctypes.c_void_p]
    lib.clang_EvalResult_getAsLongLong.restype = ctypes.c_longlong
    lib.clang_EvalResult_dispose.argtypes = [ctypes.c_void_p]
    lib.clang_EvalResult_dispose.restype = None


# --------------------------------------------------------------------------- data
@dataclass
class RawDiagnostic:
    file: str
    offset: int
    line: int
    severity: int
    text: str


@dataclass
class RawFunction:
    """One analysed function-like entity.  Attribute names follow the old backend's
    (``cyclomatic_complexity``, ``parameter_count`` ...) so the adapter stays simple."""
    name: str                          # qualified name, no parameters
    signature: str                     # qualified name + parameter types (+ cv/ref qualifiers)
    kind: str                          # function | method | constructor | destructor | conversion | lambda
    file: str                          # real path of the file the function is written in
    language: str                      # "C" | "C++"
    start_line: int
    end_line: int
    start_col: int
    start_offset: int
    end_offset: int
    cyclomatic_complexity: Optional[int]
    nloc: int = 0
    token_count: int = 0
    parameter_count: int = 0
    usr: str = ""
    is_template: bool = False
    return_type: str = ""
    warnings: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    macro_decisions: Dict[str, int] = field(default_factory=dict)      # project macro -> decisions counted
    external_macro_decisions: Dict[str, int] = field(default_factory=dict)   # system macro -> decisions NOT counted
    compile_time_decisions: int = 0     # logical operators / ?: seen only in constant-evaluated contexts (not counted)
    error_count: int = 0                # front-end errors inside the function
    withheld: bool = False
    parent_name: Optional[str] = None   # enclosing function for lambdas / local-class members
    metadata: Optional[object] = None   # Stage 2 read-only semantic metadata (RawFunctionMetadata)

    @property
    def long_name(self) -> str:
        return self.signature

    @property
    def end_offset_(self) -> int:
        return self.end_offset


@dataclass
class UnitResult:
    """Everything one translation-unit parse produced."""
    main_file: str
    language: str
    args: List[str]
    functions: List[RawFunction] = field(default_factory=list)
    diagnostics: List[RawDiagnostic] = field(default_factory=list)
    includes: List[Tuple[str, str]] = field(default_factory=list)        # (included file, including file)
    missing_includes: List[Tuple[str, str, int]] = field(default_factory=list)   # (name, file, line)
    fatal: Optional[str] = None
    unresolved_file_errors: int = 0
    stubbed: List[str] = field(default_factory=list)       # unresolvable includes replaced by empty stub headers
    macros_defined: Set[str] = field(default_factory=set)  # every macro defined in this TU (predefined, -D, headers, sources)
    skipped_ranges: Dict[str, List[Tuple[int, int]]] = field(default_factory=dict)


# --------------------------------------------------------------------------- helpers
# Scope to one parse: recovery can create headers between passes, so a global
# cache would incorrectly retain paths across jobs, symlink changes or retries.
_path_cache: ContextVar = ContextVar("clang_parse_path_cache", default=None)


def _real(path: Optional[str]) -> str:
    if not path:
        return ""
    cache = _path_cache.get()
    if cache is None:
        return os.path.realpath(path)
    if path in cache:
        return cache[path]
    value = os.path.realpath(path)
    if len(cache) < 8192:
        cache[path] = value
    return value


def _scoped_paths(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        token = _path_cache.set({})
        try:
            return fn(*args, **kwargs)
        finally:
            _path_cache.reset(token)
    return wrapped


_TYPE_REF_KINDS: Set = set()
_FUNC_KINDS: Set = set()
_RECORD_KINDS: Set = set()
_SKIP_SUBTREE: Set = set()
_LOOP_KINDS: Set = set()


def _init_kind_sets() -> None:
    if _FUNC_KINDS:
        return
    K = ci.CursorKind
    _FUNC_KINDS.update({K.FUNCTION_DECL, K.CXX_METHOD, K.CONSTRUCTOR, K.DESTRUCTOR,
                        K.CONVERSION_FUNCTION, K.FUNCTION_TEMPLATE})
    _RECORD_KINDS.update({K.CLASS_DECL, K.STRUCT_DECL, K.UNION_DECL, K.CLASS_TEMPLATE,
                          K.CLASS_TEMPLATE_PARTIAL_SPECIALIZATION})
    _TYPE_REF_KINDS.update({K.TYPE_REF, K.TEMPLATE_REF, K.NAMESPACE_REF, K.TEMPLATE_TYPE_PARAMETER,
                            K.TEMPLATE_NON_TYPE_PARAMETER, K.TEMPLATE_TEMPLATE_PARAMETER,
                            K.CXX_ACCESS_SPEC_DECL, K.OVERLOADED_DECL_REF})
    skip = {K.STATIC_ASSERT, K.CXX_UNARY_EXPR, K.REQUIRES_EXPR, K.CONCEPT_SPECIALIZATION_EXPR}
    for name in ("CXX_NOEXCEPT_EXPR", "CXX_TYPEID_EXPR_UNEVALUATED"):
        if hasattr(K, name):
            skip.add(getattr(K, name))
    _SKIP_SUBTREE.update(skip)
    _LOOP_KINDS.update({K.FOR_STMT, K.CXX_FOR_RANGE_STMT, K.WHILE_STMT})


@dataclass(frozen=True)
class Tok:
    start: int
    end: int
    text: str
    kind: str       # PUNCTUATION | KEYWORD | IDENTIFIER | LITERAL | COMMENT
    line: int


class _FileData:
    """Lazily built per-file facts: tokens, inactive (skipped) ranges, directive lines."""

    def __init__(self, tu, path: str) -> None:
        self.tu, self.path = tu, path
        self._tokens: Optional[List[Tok]] = None
        self._starts: List[int] = []
        self._ellipsis: List[int] = []
        self._elvis: List[int] = []
        self._skipped: Optional[List[Tuple[int, int]]] = None
        self._skipped_starts: List[int] = []
        self._directive_lines: Optional[Set[int]] = None
        self.size = 0

    def _file(self):
        return self.tu.get_file(self.path)

    @property
    def skipped(self) -> List[Tuple[int, int]]:
        if self._skipped is None:
            out: List[Tuple[int, int]] = []
            try:
                f = self._file()
                lst = ci.conf.lib.clang_getSkippedRanges(self.tu, f)
                if lst:
                    n = lst.contents.count
                    for i in range(n):
                        r = lst.contents.ranges[i]
                        out.append((r.start.offset, r.end.offset))
                    ci.conf.lib.clang_disposeSourceRangeList(lst)
            except Exception:  # noqa: BLE001 - ranges are an optimisation of precision, not required
                out = []
            out.sort()
            self._skipped = out
            self._skipped_starts = [s for s, _ in out]
        return self._skipped

    def is_skipped(self, offset: int) -> bool:
        ranges = self.skipped
        i = bisect.bisect_right(self._skipped_starts, offset) - 1
        return i >= 0 and ranges[i][0] <= offset < ranges[i][1]

    @property
    def tokens(self) -> List[Tok]:
        if self._tokens is None:
            toks: List[Tok] = []
            try:
                with open(self.path, "rb") as fh:
                    self.size = len(fh.read())
                f = self._file()
                extent = ci.SourceRange.from_locations(ci.SourceLocation.from_offset(self.tu, f, 0),
                                                       ci.SourceLocation.from_offset(self.tu, f, self.size))
                for t in self.tu.get_tokens(extent=extent):
                    e = t.extent
                    start, end = e.start, e.end
                    toks.append(Tok(start.offset, end.offset, t.spelling, t.kind.name, start.line))
            except Exception:  # noqa: BLE001
                toks = []
            self._tokens = [t for t in toks if t.kind != "COMMENT"]
            self._starts = [t.start for t in self._tokens]
            self._ellipsis = [t.start for t in self._tokens if t.text == "..."]
            self._elvis = [a.start for a, b in zip(self._tokens, self._tokens[1:])
                           if a.text == "?" and b.text == ":"]
        return self._tokens

    def has_marks(self, which: str, start: int, end: int) -> bool:
        """Is there a '...' (which='ellipsis') or a '?:' (which='elvis') token inside [start, end)?"""
        _ = self.tokens
        arr = self._ellipsis if which == "ellipsis" else self._elvis
        i = bisect.bisect_left(arr, start)
        return i < len(arr) and arr[i] < end

    def slice(self, start: int, end: int) -> List[Tok]:
        toks = self.tokens
        lo = bisect.bisect_left(self._starts, start)
        hi = bisect.bisect_left(self._starts, end)
        return toks[lo:hi]

    def directive_lines(self) -> Set[int]:
        if self._directive_lines is None:
            lines: Set[int] = set()
            cont = False
            try:
                with open(self.path, "r", encoding="utf-8", errors="replace") as fh:
                    for n, text in enumerate(fh, start=1):
                        stripped = text.lstrip()
                        if cont or stripped.startswith("#"):
                            lines.add(n)
                            cont = text.rstrip("\r\n").endswith("\\")
                        else:
                            cont = False
            except OSError:
                pass
            self._directive_lines = lines
        return self._directive_lines


# --------------------------------------------------------------------------- the analyser
_LOGICAL_TEXT = {"&&", "||"}
_STATEMENT_KEYWORD = {"IF_STMT": "if", "FOR_STMT": "for", "CXX_FOR_RANGE_STMT": "for", "WHILE_STMT": "while",
                      "DO_STMT": "do", "CASE_STMT": "case", "CXX_CATCH_STMT": "catch"}
_SIGNATURE_TAIL = re.compile(r"\)\s*((?:const|volatile|&&|&|\s)*)(?:noexcept(?:\s*\(.*\))?|throw\s*\(.*\))?\s*(?:->.*)?$")


class _Counter:
    """Per-entity accumulator."""
    __slots__ = ("ccn", "consumed", "excluded", "macro", "ext_macro", "compile_time", "nested_ranges")

    def __init__(self) -> None:
        self.ccn = 1
        self.consumed: Set[int] = set()
        self.excluded: List[Tuple[int, int]] = []
        self.macro: Dict[str, int] = {}
        self.ext_macro: Dict[str, int] = {}
        self.compile_time = 0
        self.nested_ranges: List[Tuple[int, int]] = []


class UnitAnalyzer:
    """Parses one translation unit and extracts every function defined in ``project_files``."""

    def __init__(self, tu, language: str, project_files: Set[str]) -> None:
        _init_kind_sets()
        self.tu, self.language, self.project_files = tu, language, project_files
        self._fd: Dict[str, _FileData] = {}
        self.macro_def_file: Dict[str, Optional[str]] = {}
        self.macro_inst: Dict[Tuple[str, int], str] = {}
        self.functions: List[RawFunction] = []
        self._seen: Set[Tuple[str, int]] = set()
        self.cursors_by_key: Dict[Tuple[str, int], object] = {}
        self.cpp = language == "C++"

    # -- file data -----------------------------------------------------------------------------
    def fd(self, path: str) -> _FileData:
        data = self._fd.get(path)
        if data is None:
            data = self._fd[path] = _FileData(self.tu, path)
        return data

    @staticmethod
    def _loc_file(cursor) -> str:
        f = cursor.location.file
        return _real(f.name) if f else ""

    def _in_project(self, cursor) -> bool:
        return self._loc_file(cursor) in self.project_files

    # -- top level ------------------------------------------------------------------------------
    def run(self) -> List[RawFunction]:
        K = ci.CursorKind
        for c in self.tu.cursor.get_children():
            k = c.kind
            if k == K.MACRO_INSTANTIATION:
                f = c.location.file
                if f is not None:
                    path = _real(f.name)
                    if path in self.project_files:
                        self.macro_inst[(path, c.location.offset)] = c.spelling
                continue
            if k == K.MACRO_DEFINITION:
                f = c.location.file
                self.macro_def_file[c.spelling] = _real(f.name) if f is not None else None
                continue
            if k == K.INCLUSION_DIRECTIVE:
                continue
            if self._in_project(c):
                self.visit_decl(c)
        return self.functions

    def visit_decl(self, c) -> None:
        K = ci.CursorKind
        k = c.kind
        if k in _FUNC_KINDS:
            if self._has_body(c):
                self.analyse_function(c, owner=None)
        elif k == K.NAMESPACE or k in (K.LINKAGE_SPEC, K.UNEXPOSED_DECL, K.FRIEND_DECL) or k in _RECORD_KINDS:
            for ch in c.get_children():
                if self._in_project(ch) or k in (K.LINKAGE_SPEC, K.UNEXPOSED_DECL, K.FRIEND_DECL):
                    self.visit_decl(ch)
        elif k in (K.VAR_DECL, K.FIELD_DECL):
            # lambdas inside namespace/class-scope initialisers are functions in their own right
            name = self._qualified_via_parents(c) or c.spelling
            for ch in self._initializer_children(c):
                self._discover(ch, name)

    @staticmethod
    def _has_body(c) -> bool:
        K = ci.CursorKind
        return any(ch.kind in (K.COMPOUND_STMT, K.CXX_TRY_STMT) for ch in c.get_children())

    # -- naming ---------------------------------------------------------------------------------
    def _qualified_via_parents(self, c) -> str:
        K = ci.CursorKind
        parts: List[str] = []
        p = c.semantic_parent
        guard = 0
        while p is not None and p.kind != K.TRANSLATION_UNIT and guard < 64:
            guard += 1
            if p.kind == K.NAMESPACE:
                parts.append(p.spelling or "(anonymous namespace)")
            elif p.kind in _RECORD_KINDS:
                parts.append(p.displayname or p.spelling or "(anonymous)")
            elif p.kind in _FUNC_KINDS:
                parts.append(self._own_name(p)[0])
            elif p.kind in (K.LINKAGE_SPEC, K.UNEXPOSED_DECL):
                pass
            else:
                break
            p = p.semantic_parent
        parts.reverse()
        own = c.spelling
        return "::".join([*parts, own]) if own else "::".join(parts)

    @staticmethod
    def _own_name(c) -> Tuple[str, str]:
        """(name incl. template arguments, parameter list text) from Clang's display name."""
        disp, spell = c.displayname, c.spelling
        if disp.startswith(spell):
            rest = disp[len(spell):]
            name = spell
            if rest.startswith("<"):
                depth = 0
                for i, ch in enumerate(rest):
                    depth += (ch == "<") - (ch == ">")
                    if depth == 0:
                        name, rest = spell + rest[:i + 1], rest[i + 1:]
                        break
            return name, rest
        idx = disp.find("(")
        return (disp[:idx], disp[idx:]) if idx >= 0 else (disp, "()")

    def _signature_tail(self, c) -> str:
        try:
            t = c.type.spelling
        except Exception:  # noqa: BLE001
            return ""
        m = _SIGNATURE_TAIL.search(t)
        tail = (m.group(1) or "").strip() if m else ""
        return (" " + re.sub(r"\s+", " ", tail)) if tail else ""

    # -- function analysis ----------------------------------------------------------------------
    def analyse_function(self, c, owner: Optional[str], kind_override: Optional[str] = None) -> None:
        K = ci.CursorKind
        path = self._loc_file(c)
        if not path or path not in self.project_files:
            return
        ext = c.extent
        key = (path, ext.start.offset)
        if key in self._seen:
            return
        self._seen.add(key)
        self.cursors_by_key[key] = c

        own, params = self._own_name(c)
        fd0 = self.fd(path)
        template_suffix = ""
        if c.kind == K.FUNCTION_TEMPLATE:
            names = self._template_param_names(fd0, ext.start.offset, ext.end.offset)
            if names is not None:
                template_suffix = f"<{', '.join(names)}>"     # part of the signature/identity, not of the display name
        elif own.endswith("<>"):
            own = self._specialization_name(fd0, c, own)
        if owner is None:
            name = self._qualified_via_parents(c)
            if own != c.spelling and name.endswith(c.spelling):          # keep template arguments of specialisations
                name = name[: len(name) - len(c.spelling)] + own
        else:
            name = f"{owner}::{own}"
        kind = kind_override or {K.CONSTRUCTOR: "constructor", K.DESTRUCTOR: "destructor",
                                 K.CONVERSION_FUNCTION: "conversion", K.CXX_METHOD: "method"}.get(c.kind, "function")
        if kind == "method" and not c.semantic_parent.kind in _RECORD_KINDS:
            kind = "function"
        signature = f"{name}{template_suffix}{params}{self._signature_tail(c)}"

        fd = self.fd(path)
        counter = _Counter()
        children = list(c.get_children())
        body_start = None
        for ch in children:
            if ch.kind == K.COMPOUND_STMT:
                body_start = ch.extent.start.offset
                break
            if ch.kind == K.CXX_TRY_STMT:              # function-try-block: the initialiser list sits between
                inner = next((g for g in ch.get_children() if g.kind == K.COMPOUND_STMT), None)   # 'try' and '{'
                body_start = inner.extent.start.offset if inner is not None else ch.extent.start.offset
                break
        init_start = self._ctor_init_start(c, children, fd, body_start) if c.kind == K.CONSTRUCTOR else None
        n_params = 0
        for ch in children:
            ck = ch.kind
            if ck == K.PARM_DECL:
                n_params += 1
                for sub in ch.get_children():
                    self._discover(sub, name)               # lambdas inside default arguments
            elif ck in (K.COMPOUND_STMT, K.CXX_TRY_STMT):
                self._walk([ch], counter, name, fd)
            elif init_start is not None and ch.extent.start.offset >= init_start and ck not in _TYPE_REF_KINDS \
                    and body_start is not None and ch.extent.start.offset < body_start:
                self._walk([ch], counter, name, fd)
        start, end = ext.start, ext.end
        decl_line, decl_col = start.line, start.column
        if c.kind == K.FUNCTION_TEMPLATE or self._has_template_header(fd, start.offset):
            pos = self._after_template_headers(fd, start.offset, end.offset)
            if pos is not None:
                decl_line, decl_col = pos.line, 1
        self._finish(RawFunction(
            name=name, signature=signature, kind=kind, file=path, language=self.language,
            start_line=decl_line, end_line=end.line, start_col=decl_col,
            start_offset=start.offset, end_offset=end.offset, cyclomatic_complexity=counter.ccn,
            parameter_count=n_params, usr=c.get_usr() or "", is_template=c.kind == K.FUNCTION_TEMPLATE,
            return_type=(c.result_type.spelling if c.kind not in (K.CONSTRUCTOR, K.DESTRUCTOR) else "")),
            counter, fd, body_start, init_start)

    @staticmethod
    def _template_param_names(fd: _FileData, start: int, end: int) -> Optional[List[str]]:
        """Names of the parameters of the LAST ``template <...>`` header of a declaration (``T``, ``N``,
        ``A...``): they are part of a function template's identity."""
        toks = fd.slice(start, end)
        i, last = 0, None
        while i + 1 < len(toks) and toks[i].text == "template" and toks[i + 1].text == "<":
            depth, j, parts, cur = 0, i + 1, [], []
            while j < len(toks):
                t = toks[j].text
                if t in ("<", "(", "[", "{"):
                    depth += 1
                    if depth == 1:
                        j += 1
                        continue
                elif t in (">", ")", "]", "}"):
                    depth -= 1
                    if depth == 0:
                        break
                elif t == ">>":
                    depth -= 2
                    if depth <= 0:
                        break
                elif t == "," and depth == 1:
                    parts.append(cur)
                    cur = []
                    j += 1
                    continue
                cur.append(toks[j])
                j += 1
            parts.append(cur)
            last = parts
            i = j + 1
        if last is None:
            return None
        names = []
        for part in last:
            texts = []
            for t in part:
                if t.text == "=":
                    break
                texts.append(t)
            ids = [t.text for t in texts if t.kind == "IDENTIFIER"]
            name = ids[-1] if ids else "?"
            if any(t.text == "..." for t in texts):
                name += "..."
            names.append(name)
        return names

    @staticmethod
    def _specialization_name(fd: _FileData, c, own: str) -> str:
        """``max_of<>`` (Clang's display of an explicit specialisation) -> ``max_of<long>`` from the source."""
        toks = fd.slice(c.location.offset, c.extent.end.offset)
        if len(toks) > 2 and toks[1].text == "<":
            depth, out = 0, []
            for t in toks[1:]:
                depth += t.text.count("<") if t.text in ("<",) else 0
                if t.text == ">":
                    depth -= 1
                elif t.text == ">>":
                    depth -= 2
                out.append(t.text)
                if depth <= 0:
                    break
            return toks[0].text + "".join(out)
        return own

    @staticmethod
    def _has_template_header(fd: _FileData, offset: int) -> bool:
        t = fd.slice(offset, offset + 1)
        return bool(t) and t[0].text == "template"

    @staticmethod
    def _after_template_headers(fd: _FileData, start: int, end: int) -> Optional[Tok]:
        """First token after the leading ``template <...>`` header(s): the line where the declaration itself
        begins (a function template is reported where its declaration starts, like any other function)."""
        toks = fd.slice(start, end)
        i = 0
        while i + 1 < len(toks) and toks[i].text == "template" and toks[i + 1].text == "<":
            depth, j = 0, i + 1
            while j < len(toks):
                depth += toks[j].text.count("<") - toks[j].text.count(">") if toks[j].text in ("<", ">", ">>") else 0
                if toks[j].text == ">>":
                    depth += 0
                if depth <= 0:
                    break
                j += 1
            i = j + 1
        return toks[i] if i < len(toks) else None

    def _ctor_init_start(self, c, children, fd: _FileData, body_start: Optional[int]) -> Optional[int]:
        """Offset just after the ':' that opens the member-initialiser list (None if there is none)."""
        if body_start is None:
            return None
        toks = fd.slice(c.extent.start.offset, body_start)
        depth, seen_params = 0, False
        for i, t in enumerate(toks):
            if t.text in ("(", "[", "{"):
                depth += 1
            elif t.text in (")", "]", "}"):
                depth -= 1
                if depth == 0:
                    seen_params = True
            elif t.text == ":" and depth == 0 and seen_params:
                # skip a trailing requires-clause that may contain '?:'-free text; first ':' after the
                # parameter list is the initialiser-list colon
                return t.end
        return None

    def _finish(self, fn: RawFunction, counter: _Counter, fd: _FileData, body_start: Optional[int],
                init_start: Optional[int]) -> None:
        toks = fd.slice(fn.start_offset, fn.end_offset)
        live = [t for t in toks if not fd.is_skipped(t.start)]
        nested = counter.nested_ranges
        fn.token_count = len(live)
        fn.nloc = len({t.line for t in live})
        fn.macro_decisions = dict(counter.macro)
        fn.external_macro_decisions = dict(counter.ext_macro)
        fn.compile_time_decisions = counter.compile_time
        fn._reconcile = (counter, body_start, init_start, live)          # type: ignore[attr-defined]
        self.functions.append(fn)

    # ---- unreliable-parse detection (token reconciliation) ----------------------------------------
    def unaccounted_tokens(self, fn: RawFunction, strict_ampamp: bool) -> List[Tok]:
        counter, body_start, init_start, live = fn._reconcile      # type: ignore[attr-defined]
        if body_start is None:
            return []
        region_start = init_start if init_start is not None else body_start
        excluded = counter.excluded + counter.nested_ranges + self._macro_invocation_ranges(fn.file, live)
        out: List[Tok] = []
        directive_lines = self.fd(fn.file).directive_lines()      # '#if', '#elif' ... are preprocessor directives, not decisions
        ops = {"if", "for", "while", "case", "catch", "?", "||", "&&"}
        if self.cpp:
            ops |= {"and", "or"}
        for t in live:
            if t.start < region_start or t.text not in ops or t.start in counter.consumed or t.line in directive_lines:
                continue
            if t.text == "&&" and not strict_ampamp:
                continue
            if t.kind not in ("KEYWORD", "PUNCTUATION", "IDENTIFIER"):
                continue
            if any(s <= t.start < e for s, e in excluded):
                continue
            out.append(t)
        return out

    def _macro_invocation_ranges(self, path: str, live: List[Tok]) -> List[Tuple[int, int]]:
        """Source ranges of macro invocations (name through the closing parenthesis).  Whatever is written
        inside is accounted for by the macro's expansion, not by token reconciliation."""
        ranges: List[Tuple[int, int]] = []
        n = len(live)
        i = 0
        while i < n:
            t = live[i]
            if (path, t.start) in self.macro_inst:
                end = t.end
                if i + 1 < n and live[i + 1].text == "(" and live[i + 1].start == t.end or \
                        (i + 1 < n and live[i + 1].text == "(" and self._function_like(t.text)):
                    depth, j = 0, i + 1
                    while j < n:
                        if live[j].text == "(":
                            depth += 1
                        elif live[j].text == ")":
                            depth -= 1
                            if depth == 0:
                                end = live[j].end
                                break
                        j += 1
                ranges.append((t.start, end))
            i += 1
        return ranges

    def _function_like(self, name: str) -> bool:
        return True            # a macro name directly followed by '(' is an invocation of a function-like macro

    # ---- walking ----------------------------------------------------------------------------------
    def _is_macro_expansion_start(self, path: str, offset: int) -> Optional[str]:
        return self.macro_inst.get((path, offset))

    def _classify_origin(self, fd: _FileData, node, expect_text: Sequence[str], depth0_ok: bool = True
                         ) -> Tuple[Optional[str], bool]:
        """(macro name or None, from_project_macro).  A decision is macro-generated when the
        decision token itself is not written at the top level of the node's source text."""
        ext = node.extent
        toks = fd.slice(ext.start.offset, ext.end.offset)
        depth = 0
        for t in toks:
            if t.text in ("(", "[", "{"):
                depth += 1
            elif t.text in (")", "]", "}"):
                depth -= 1
            elif depth == 0 and t.text in expect_text:
                return None, True                              # literally written here
        # not written: find the macro responsible (first top-level token that starts an expansion)
        depth = 0
        for t in toks:
            if t.text in ("(", "[", "{"):
                depth += 1
            elif t.text in (")", "]", "}"):
                depth -= 1
            name = self.macro_inst.get((fd.path, t.start))
            if name and depth == 0:
                return name, self._is_project_macro(name)
        name = self.macro_inst.get((fd.path, ext.start.offset))
        if name:
            return name, self._is_project_macro(name)
        return "<macro>", True

    def _is_project_macro(self, name: str) -> bool:
        if name not in self.macro_def_file:
            return True
        f = self.macro_def_file[name]
        return f is None or f in self.project_files        # command-line (-D) or project-defined

    def _count(self, counter: _Counter, fd: _FileData, node, expect_text: Sequence[str],
               consume_at: Optional[int]) -> bool:
        macro, project = self._classify_origin(fd, node, expect_text)
        if macro is None:
            counter.ccn += 1
            if consume_at is not None:
                counter.consumed.add(consume_at)
            return True
        if project:
            counter.ccn += 1
            counter.macro[macro] = counter.macro.get(macro, 0) + 1
            return True
        counter.ext_macro[macro] = counter.ext_macro.get(macro, 0) + 1
        return False

    def _logical_op_offset(self, fd: _FileData, node, lhs) -> Optional[int]:
        start = lhs.extent.end.offset
        for t in fd.slice(start, node.extent.end.offset):
            if t.text in ("&&", "||") or (self.cpp and t.text in ("and", "or")):
                return t.start
        return None

    def _discover(self, root, owner: str) -> None:
        """Find lambdas / local classes below ``root`` without counting anything for an owner."""
        dummy = _Counter()
        path = self._loc_file(root)
        fd = self.fd(path) if path else None
        if fd is None:
            return
        self._walk([root], dummy, owner, fd, count=False)

    def _initializer_children(self, c, children=None) -> List:
        K = ci.CursorKind
        path = self._loc_file(c)
        if not path:
            return []
        fd = self.fd(path)
        name_off = c.location.offset
        end = c.extent.end.offset
        toks = fd.slice(name_off, end)
        depth, init_off = 0, None
        for t in toks[1:]:
            if t.text in ("(", "{", "=") and depth == 0:
                init_off = t.start
                break
            if t.text == "[":
                depth += 1
            elif t.text == "]":
                depth -= 1
        if init_off is None:
            return []
        # Reuse children already enumerated by _walk. Do not change source-range filtering.
        return [ch for ch in (c.get_children() if children is None else children)
                if ch.extent.start.offset >= init_off]

    def _walk(self, roots: Sequence, counter: _Counter, owner: str, fd: _FileData,
              count: bool = True, ct: bool = False) -> None:
        K = ci.CursorKind
        stack: List[Tuple[object, bool]] = [(r, ct) for r in reversed(list(roots))]
        lib = ci.conf.lib
        while stack:
            n, in_ct = stack.pop()
            k = n.kind
            if k == K.LAMBDA_EXPR:
                self._lambda(n, counter, owner, fd, count, in_ct)
                continue
            if k in _RECORD_KINDS:
                self._local_class(n, counter, owner)
                continue
            if k in _FUNC_KINDS:                                   # GNU nested function / local declaration
                if self._has_body(n):
                    self._record_nested(counter, n)
                    self.analyse_function(n, owner=owner)
                continue
            if k in _SKIP_SUBTREE:
                ext = n.extent
                counter.excluded.append((ext.start.offset, ext.end.offset))
                if count:
                    counter.compile_time += self._count_logic_tokens(fd, n)
                continue
            if k == K.UNEXPOSED_EXPR and self.cpp is not None:
                ext = n.extent
                s0, e0 = ext.start.offset, ext.end.offset
                first = fd.slice(s0, s0 + 1)
                if fd.has_marks("elvis", s0, e0) or fd.has_marks("ellipsis", s0, e0) \
                        or (first and first[0].text == "noexcept"):
                    if first and first[0].text == "noexcept":
                        counter.excluded.append((s0, e0))
                        continue
                    if count and not in_ct:
                        if self._elvis_decision(fd, n, counter):
                            pass
                        elif self.cpp:
                            self._fold_decisions(fd, n, counter)
            children = list(n.get_children())

            if k == K.IF_STMT:
                self._if_stmt(n, children, counter, fd, stack, in_ct, count)
                continue
            if k == K.DO_STMT:
                self._do_stmt(n, children, counter, fd, stack, in_ct, count)
                continue
            if count and not in_ct:
                if k in (K.FOR_STMT, K.CXX_FOR_RANGE_STMT, K.WHILE_STMT, K.CXX_CATCH_STMT):
                    self._count(counter, fd, n, (_STATEMENT_KEYWORD[k.name],), n.extent.start.offset)
                elif k == K.CASE_STMT:
                    self._count(counter, fd, n, ("case",), n.extent.start.offset)
                elif k == K.CONDITIONAL_OPERATOR and children:
                    q = next((t.start for t in fd.slice(children[0].extent.end.offset, n.extent.end.offset)
                              if t.text == "?"), None)
                    self._count(counter, fd, n, ("?",), q)
                elif k == K.BINARY_OPERATOR and len(children) == 2:
                    op = lib.clang_getCursorBinaryOperatorKind(n)
                    if op in (_OP_LAND, _OP_LOR):
                        texts = ("&&", "and") if op == _OP_LAND else ("||", "or")
                        off = self._logical_op_offset(fd, n, children[0])
                        self._count(counter, fd, n, texts if self.cpp else texts[:1], off)
                elif hasattr(K, "SEH_EXCEPT_STMT") and k == K.SEH_EXCEPT_STMT:
                    counter.ccn += 1
            elif count and in_ct and k in (K.CONDITIONAL_OPERATOR, K.BINARY_OPERATOR):
                if k == K.CONDITIONAL_OPERATOR or lib.clang_getCursorBinaryOperatorKind(n) in (_OP_LAND, _OP_LOR):
                    counter.compile_time += 1

            if k == K.CASE_STMT and children:                       # label expression is a constant
                for lab in children[:-1]:
                    counter.excluded.append((lab.extent.start.offset, lab.extent.end.offset))
                children = children[-1:]
            elif k == K.VAR_DECL:
                skip_init = self._is_constexpr_var(fd, n)
                init = self._initializer_children(n, children)
                for ch in reversed(init):
                    stack.append((ch, in_ct or skip_init))
                if skip_init:
                    counter.excluded.append((n.location.offset, n.extent.end.offset))
                continue
            for ch in reversed(children):
                if ch.kind in _TYPE_REF_KINDS:
                    continue
                stack.append((ch, in_ct))

    # -- individual constructs ------------------------------------------------------------------
    def _count_logic_tokens(self, fd: _FileData, n) -> int:
        ext = n.extent
        return sum(1 for t in fd.slice(ext.start.offset, ext.end.offset)
                   if t.text in ("&&", "||") or t.text == "?")

    def _is_constexpr_var(self, fd: _FileData, n) -> bool:
        if not self.cpp:
            return False
        for t in fd.slice(n.extent.start.offset, n.location.offset):
            if t.text in ("constexpr", "constinit"):
                return True
        return False

    def _if_stmt(self, n, children, counter, fd, stack, in_ct, count) -> None:
        ext = n.extent
        toks = fd.slice(ext.start.offset, min(ext.end.offset, ext.start.offset + 1) + 400)
        compile_time = False
        if len(toks) >= 2 and toks[0].text == "if" and toks[1].text in ("constexpr", "consteval"):
            compile_time = True
        if count and not in_ct:
            self._count(counter, fd, n, ("if",), ext.start.offset)
        cond_idx = None
        if compile_time and toks[1].text == "constexpr":
            # the condition is the last child that ends before the ')' closing the if-header
            depth, close = 0, None
            for t in fd.slice(ext.start.offset, ext.end.offset):
                if t.text == "(":
                    depth += 1
                elif t.text == ")":
                    depth -= 1
                    if depth == 0:
                        close = t.start
                        break
            if close is not None:
                inside = [i for i, ch in enumerate(children) if ch.extent.end.offset <= close]
                if inside:
                    cond_idx = inside[-1]
        for i in range(len(children) - 1, -1, -1):
            ch = children[i]
            if i == cond_idx:
                counter.excluded.append((ch.extent.start.offset, ch.extent.end.offset))
                stack.append((ch, True))
            else:
                stack.append((ch, in_ct))

    def _const_zero(self, n) -> bool:
        """Does this expression evaluate to a constant 0 (idiom ``do { ... } while (0)``)?"""
        try:
            res = ci.conf.lib.clang_Cursor_Evaluate(n)
        except Exception:  # noqa: BLE001
            return False
        if not res:
            return False
        try:
            if ci.conf.lib.clang_EvalResult_getKind(res) == 1:        # CXEval_Int
                return ci.conf.lib.clang_EvalResult_getAsLongLong(res) == 0
            return False
        finally:
            ci.conf.lib.clang_EvalResult_dispose(res)

    def _do_stmt(self, n, children, counter, fd, stack, in_ct, count) -> None:
        ext = n.extent
        if count and not in_ct and children:
            cond = children[-1]
            if self._const_zero(cond):
                # body runs exactly once: not a loop decision (documented convention)
                counter.consumed.update(t.start for t in fd.slice(children[0].extent.end.offset, cond.extent.start.offset)
                                        if t.text == "while")
            else:
                macro, project = self._classify_origin(fd, n, ("do",))
                if macro is None:
                    counter.ccn += 1
                    for t in fd.slice(children[0].extent.end.offset, ext.end.offset):
                        if t.text == "while":
                            counter.consumed.add(t.start)
                            break
                elif project:
                    counter.ccn += 1
                    counter.macro[macro] = counter.macro.get(macro, 0) + 1
                else:
                    counter.ext_macro[macro] = counter.ext_macro.get(macro, 0) + 1
        for ch in reversed(children):
            stack.append((ch, in_ct))

    def _elvis_decision(self, fd: _FileData, n, counter: _Counter) -> bool:
        """GNU ``a ?: b`` (Clang's BinaryConditionalOperator is not exposed as CONDITIONAL_OPERATOR)."""
        ext = n.extent
        toks = fd.slice(ext.start.offset, ext.end.offset)
        depth = 0
        for i, t in enumerate(toks):
            if t.text in ("(", "[", "{"):
                depth += 1
            elif t.text in (")", "]", "}"):
                depth -= 1
            elif depth == 0 and t.text == "?" and i + 1 < len(toks) and toks[i + 1].text == ":":
                self._count(counter, fd, n, ("?",), t.start)
                return True
        return False

    def _fold_decisions(self, fd: _FileData, n, counter: _Counter) -> bool:
        ext = n.extent
        toks = fd.slice(ext.start.offset, ext.end.offset)
        if len(toks) < 4 or toks[0].text != "(" or toks[-1].text != ")" or not any(t.text == "..." for t in toks):
            return False
        depth, hits = 0, []
        for i, t in enumerate(toks):
            if t.text in ("(", "[", "{"):
                depth += 1
            elif t.text in (")", "]", "}"):
                depth -= 1
            elif depth == 1 and t.text in ("&&", "||", "and", "or"):
                prev = toks[i - 1].text if i else ""
                nxt = toks[i + 1].text if i + 1 < len(toks) else ""
                if prev == "..." or nxt == "...":
                    hits.append(t)
        for t in hits:
            counter.ccn += 1
            counter.consumed.add(t.start)
        return bool(hits)

    def _record_nested(self, counter: _Counter, n) -> None:
        counter.nested_ranges.append((n.extent.start.offset, n.extent.end.offset))

    def _lambda(self, n, counter, owner, fd, count, in_ct) -> None:
        K = ci.CursorKind
        ext = n.extent
        self._record_nested(counter, n)
        name = f"{owner}::(lambda at line {ext.start.line})"
        children = list(n.get_children())
        body = next((c for c in children if c.kind == K.COMPOUND_STMT), None)
        body_start = body.extent.start.offset if body is not None else None
        requires_off = None
        for t in fd.slice(ext.start.offset, body_start if body_start is not None else ext.end.offset):
            if t.text == "requires":
                requires_off = t.start
                break
        # capture initialisers are evaluated by the ENCLOSING function
        param_seen = False
        for ch in children:
            ck = ch.kind
            if ck == K.PARM_DECL:
                param_seen = True
                continue
            if ck == K.COMPOUND_STMT:
                break
            if ck in _TYPE_REF_KINDS or not ck.is_expression():
                continue
            if requires_off is not None and ch.extent.start.offset > requires_off:
                continue
            if body_start is not None and ch.extent.start.offset >= body_start:
                continue
            if not param_seen:
                self._walk([ch], counter, owner, fd, count=count, ct=in_ct)
        # the lambda's own entry
        path = fd.path
        key = (path, ext.start.offset)
        if key in self._seen or body is None:
            return
        self._seen.add(key)
        self.cursors_by_key[key] = n
        lcounter = _Counter()
        n_params = 0
        for ch in children:
            if ch.kind == K.PARM_DECL:
                n_params += 1
                for sub in ch.get_children():
                    self._discover(sub, name)
        self._walk([body], lcounter, name, fd)
        self._finish(RawFunction(
            name=name, signature=f"{name}({', '.join(self._param_types(children))})", kind="lambda", file=path,
            language=self.language, start_line=ext.start.line, end_line=ext.end.line,
            start_col=ext.start.column, start_offset=ext.start.offset, end_offset=ext.end.offset,
            cyclomatic_complexity=lcounter.ccn, parameter_count=n_params, parent_name=owner,
            usr=""), lcounter, fd, body_start, None)

    @staticmethod
    def _param_types(children) -> List[str]:
        K = ci.CursorKind
        out = []
        for ch in children:
            if ch.kind == K.PARM_DECL:
                out.append(ch.type.spelling)
        return out

    def _local_class(self, n, counter, owner) -> None:
        """A class declared inside a function: its member functions are separate entities."""
        K = ci.CursorKind
        if not n.is_definition():
            return
        cname = n.spelling or "(anonymous)"
        prefix = f"{owner}::{cname}"
        counter.nested_ranges.append((n.extent.start.offset, n.extent.end.offset))
        for ch in n.get_children():
            ck = ch.kind
            if ck in _FUNC_KINDS:
                if self._has_body(ch):
                    self.analyse_function(ch, owner=prefix)
            elif ck in _RECORD_KINDS:
                self._local_class(ch, counter, prefix)
            elif ck in (K.FIELD_DECL, K.VAR_DECL):
                for sub in self._initializer_children(ch):
                    self._discover(sub, f"{prefix}::{ch.spelling}")
            elif ck == K.FRIEND_DECL:
                for sub in ch.get_children():
                    if sub.kind in _FUNC_KINDS and self._has_body(sub):
                        self.analyse_function(sub, owner=prefix)


# --------------------------------------------------------------------------- driver
_TU_OPTIONS = 0
# Experiment-only observer, scoped by caller and never enabled by UI/CLI.
_retained_unit_sink: ContextVar = ContextVar("retained_unit_experiment_sink", default=None)


@dataclass
class PendingUnit:
    """Private native lifetime: the recovery loop retains only its current TU.

    No Cursor/TU object crosses a worker, job or persisted export boundary.
    """
    result: UnitResult
    tu: object
    index: object
    project_files: Set[str]
    metadata_targets: object = None
    finished: bool = False

    def finish(self) -> UnitResult:
        if not self.finished:
            self.finished = True
            try:
                if self.tu is not None and not self.result.fatal:
                    _finish_unit(self.result, self.tu, self.project_files, self.metadata_targets)
            except BaseException:
                self.result.fatal = "Translation-unit inventory did not complete"
                self.result.functions.clear()
                raise
            finally:
                self.tu = None
                self.index = None
        return self.result


@_scoped_paths
def prepare_unit(path: str, language: str, args: Sequence[str], project_files: Set[str],
                 *, metadata_targets=None) -> PendingUnit:
    """Open the real compiler TU and collect diagnostics, without walking its AST.

    Include discovery/recovery can discard this TU without paying for inventory
    and semantic collection. Only the chosen TU is finalized.
    """
    ensure_runtime()
    _init_kind_sets()
    lang_args = (["-x", "c++", "-std=gnu++20"] if language == "C++" else ["-x", "c", "-std=gnu17"])
    final = [*lang_args, "-ferror-limit=0", "-w", *args]
    # a user-supplied -std= later on the command line wins over the default above
    for d in builtin_include_dirs():
        final += ["-isystem", d]
    result = UnitResult(main_file=_real(path), language=language, args=final)
    index = ci.Index.create()
    opts = ci.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD
    try:
        tu = index.parse(path, args=final, options=opts)
    except ci.TranslationUnitLoadError as exc:
        result.fatal = f"The compiler front-end could not parse this file ({exc})"
        return PendingUnit(result, None, index, project_files, metadata_targets)
    for d in tu.diagnostics:
        loc = d.location
        file = _real(loc.file.name) if loc.file else ""
        result.diagnostics.append(RawDiagnostic(file, loc.offset, loc.line, d.severity, d.spelling))
        m = re.match(r"'([^']+)' file not found", d.spelling)
        if m and d.severity >= 3:
            result.missing_includes.append((m.group(1), file, loc.line))
    for inc in tu.get_includes():
        result.includes.append((_real(inc.include.name), _real(inc.source.name) if inc.source else ""))
    return PendingUnit(result, tu, index, project_files, metadata_targets)


@_scoped_paths
def _finish_unit(result, tu, project_files, metadata_targets):
    analyzer = UnitAnalyzer(tu, result.language, project_files)
    try:
        analyzer.run()
    except RecursionError:
        result.fatal = "The source is too deeply nested to analyse"
        return result
    result.functions = analyzer.functions
    result.macros_defined = set(analyzer.macro_def_file)
    _apply_diagnostics(analyzer, result)
    from core.complexity.metadata_collector import enrich_unit_metadata
    enrich_unit_metadata(
        result.functions,
        analyzer.cursors_by_key,
        project_files,
        tu=tu,
        main_file=result.main_file,
        macro_inst=analyzer.macro_inst,
        macro_def_file=analyzer.macro_def_file,
        metadata_targets=metadata_targets,
    )
    for p in project_files:
        if p in analyzer._fd or p == result.main_file:
            try:
                result.skipped_ranges[p] = list(analyzer.fd(p).skipped)
            except Exception:  # noqa: BLE001
                pass
    sink = _retained_unit_sink.get()
    if sink is not None and not result.fatal:
        sink(result, analyzer)
    return result



def parse_unit(path: str, language: str, args: Sequence[str], project_files: Set[str],
               *, assume_header_cpp: bool = False, metadata_targets=None) -> UnitResult:
    """Parse and extract every function in the requested configuration."""
    return prepare_unit(path, language, args, project_files, metadata_targets=metadata_targets).finish()


def _apply_diagnostics(an: UnitAnalyzer, result: UnitResult) -> None:
    """Attach front-end errors to the functions they affect and withhold unreliable values."""
    errs_by_file: Dict[str, List[RawDiagnostic]] = {}
    for d in result.diagnostics:
        if d.severity >= 3 and "file not found" not in d.text:
            errs_by_file.setdefault(d.file, []).append(d)
    for lst in errs_by_file.values():
        lst.sort(key=lambda d: d.offset)
    fatals = [d for d in result.diagnostics if d.severity >= 4 and not (d.text.endswith("file not found") and result.stubbed)]
    for fn in result.functions:
        fd = an.fd(fn.file)
        lst = errs_by_file.get(fn.file, [])
        hits = [d for d in lst if fn.start_offset <= d.offset <= fn.end_offset]
        prefix_start = _declaration_prefix_start(fd, fn.start_offset)
        hits += [d for d in lst if prefix_start <= d.offset < fn.start_offset]
        # a nested entity's errors are reported on it, not only on its parent: keep as found
        # After a FATAL error Clang suppresses every later diagnostic, so silence proves nothing: such
        # functions get the strict reconciliation as if they had errors.
        suppressed = [d for d in fatals if d.file != fn.file or d.offset < fn.start_offset]
        if suppressed and not hits:
            hits = [RawDiagnostic(fn.file, fn.start_offset, fn.start_line, 4,
                                  "diagnostics are suppressed after a fatal error: " + suppressed[0].text[:80])]
        fn.error_count = len(hits)
        if not hits:
            if fn.cyclomatic_complexity is not None:
                missing = an.unaccounted_tokens(fn, strict_ampamp=False)
                if missing:
                    fn.warnings.append(
                        f"{len(missing)} decision token(s) written in this function were not matched by the compiler's "
                        f"syntax tree (first: '{missing[0].text}' at line {missing[0].line}): complexity may be understated")
            continue
        missing = an.unaccounted_tokens(fn, strict_ampamp=True)
        sample = hits[0]
        detail = f"'{sample.text[:80]}' (line {sample.line})"
        macro_like = [d for d in hits if _MACRO_LIKE.search(d.text)]
        if macro_like and not missing:
            # An undeclared name used like a function/value/type may be a MACRO from a header or build flag we do not
            # have; its body could contain decisions that are invisible here, so the count is only a lower bound.
            names = sorted({m.group(1) for d in macro_like for m in [re.search(r"'([^']+)'", d.text)] if m})
            lower = fn.cyclomatic_complexity
            fn.warnings.append(
                f"Complexity withheld: {', '.join(repr(n) for n in names[:4])}{'...' if len(names) > 4 else ''} "
                f"is not declared in the analysed context and may be a macro (or a function from a missing header) whose "
                f"decisions cannot be seen; the syntax tree gives only a lower bound of {lower}. Provide the missing headers, "
                f"include paths, or compiler flags/compile_commands.json")
            fn.cyclomatic_complexity = None
            fn.withheld = True
            continue
        if missing:
            fn.warnings.append(
                f"Complexity withheld: the compiler front-end reported {len(hits)} error(s) inside this function "
                f"(e.g. {detail}) and {len(missing)} decision token(s) (first: '{missing[0].text}' at line "
                f"{missing[0].line}) could not be matched in the recovered syntax tree, so the value would be unreliable. "
                f"Provide the missing headers/include paths or compile_commands.json")
            fn.cyclomatic_complexity = None
            fn.withheld = True
        else:
            fn.warnings.append(
                f"The compiler front-end reported {len(hits)} error(s) inside this function (e.g. {detail}); every "
                f"decision token written here was matched in the syntax tree, so the value was kept. "
                f"Provide the missing headers/include paths for a fully verified result")


_MACRO_LIKE = re.compile(r"use of undeclared identifier|call to undeclared function|implicit declaration of function|unknown type name")


def _declaration_prefix_start(fd: _FileData, fn_start: int) -> int:
    """Offset where the declaration that contains ``fn_start`` begins (after the previous ';', '{' or '}'
    that is not part of a preprocessor directive), so that errors in attribute macros / return types
    written before the function's own source range are attributed to it."""
    directive = fd.directive_lines()
    toks = fd.tokens
    i = bisect.bisect_left(fd._starts, fn_start) - 1
    start = fn_start
    while i >= 0:
        t = toks[i]
        if t.line in directive:
            break
        if t.text in (";", "{", "}"):
            break
        start = t.start
        i -= 1
    return start


def scan_includes(path: str, language: str, include_roots: Sequence[str] = ()) -> Tuple[List[str], List[str]]:
    """Files really included by ``path`` in the default configuration (inactive ``#if`` branches do not
    contribute), found by preprocessing + parsing declarations only.  Returns (included real paths,
    names that could not be found).  Missing includes that match ``include_roots`` are retried."""
    ensure_runtime()
    lang_args = ["-x", "c++", "-std=gnu++20"] if language == "C++" else ["-x", "c", "-std=gnu17"]
    extra: List[str] = [f"-I{r}" for r in include_roots]
    index = ci.Index.create()
    opts = ci.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD | ci.TranslationUnit.PARSE_SKIP_FUNCTION_BODIES
    tu = index.parse(path, args=[*lang_args, "-ferror-limit=0", "-w", *extra], options=opts)
    included = [_real(i.include.name) for i in tu.get_includes()]
    missing = [m.group(1) for d in tu.diagnostics if d.severity >= 3
               for m in [re.match(r"'([^']+)' file not found", d.spelling)] if m]
    return included, missing
