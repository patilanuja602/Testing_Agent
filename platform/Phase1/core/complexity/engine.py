"""Cyclomatic Complexity Module: adapter between the application and the compiler-aware backend
(:mod:`core.complexity.clang_backend`, libclang).

Workflow (everything runs locally, in-process):

1. ``begin_project(selected, all_files, build)`` parses every selected *source* file once per build
   configuration (``compile_commands.json`` entry, user flags, or - when nothing is known - the default
   configuration plus a few explored alternatives) and records the functions defined in selected files,
   including functions in headers reached through those translation units.
2. ``analyze_file(...)`` returns the results for one file (headers are answered from the translation
   units that include them, so a header shared by many sources is reported once per distinct result,
   not once per includer).

Counting convention: ``docs/COUNTING_CONVENTION.md``.  Build configuration: ``docs/BUILD_CONFIGURATION.md``.
"""
from __future__ import annotations

import atexit
import os
import re
import shutil
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass, field, replace
from importlib import metadata
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from core.complexity import build_config as bc
from core.complexity import clang_backend as cb
from core.complexity.metadata_collector import compute_file_sha256
from models.analysis_result import (
    AnalysisStatus, ConfigFunctionMetadata, FileResult, FunctionResult, Language,
    MetadataAvailability, ReturnTypeInfo, SourceMetadata, SourceRangeInfo, StagedFile,
)

ENGINE_NAME = "Clang AST complexity analyzer"
ENGINE_VERSION = "2.0.0"
HEADER_SUFFIXES = {".h", ".hpp", ".hh", ".hxx"}
MAX_INCLUDE_ROUNDS = 4
DEFAULT_LABEL = "default (no -D)"
FIXED_LABELS = (DEFAULT_LABEL, "build database", "user flags")


class EngineUnavailableError(RuntimeError):
    """The compiler front-end (libclang) could not be loaded (incomplete installation)."""


@dataclass
class _Row:
    fn: cb.RawFunction
    language: str
    label: str
    tu: str                 # display path of the translation unit it was found through
    main: str               # real path of that translation unit's main file
    basis: str


class _Cfg(NamedTuple):
    label: str
    args: List[str]
    basis: str
    notes: List[str]
    toolchain: List[str]
    config_id: str


@dataclass
class _FileAcc:
    display: str
    language: str
    rows: List[_Row] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    basis: Set[str] = field(default_factory=set)
    configurations: List[str] = field(default_factory=list)
    fatal: Optional[str] = None
    parsed: bool = False
    duration: float = 0.0
    config_dependent: bool = False
    possibly_missing: List[str] = field(default_factory=list)
    toolchain: List[str] = field(default_factory=list)       # why the analysis context differs from the real compiler/target
    undefined_macros: List[str] = field(default_factory=list)  # tested by #if/#ifdef but defined nowhere in the analysed context
    stubbed: List[str] = field(default_factory=list)          # includes that were not found (treated as empty)
    error_outside: int = 0                                     # compiler errors not inside any function


def _real(p: Any) -> str:
    return os.path.realpath(str(p))


_DIRECTIVE = re.compile(r"^[ \t]*#[ \t]*(if|ifdef|ifndef|elif|elifdef|elifndef)\b(.*)$", re.M)
_DEFINE = re.compile(r"^[ \t]*#[ \t]*(?:define|undef)[ \t]+([A-Za-z_]\w*)", re.M)
_IDENT = re.compile(r"[A-Za-z_]\w*")
_RESERVED = {"defined", "if", "else", "true", "false", "and", "or", "not", "sizeof"}


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    return text.replace("\\\n", " ")


def candidate_macros(paths: Sequence[str], limit: int) -> Tuple[List[str], bool]:
    """Names that conditional-compilation directives test (candidates for configuration exploration).
    Names defined/undefined inside the project (include guards, local switches) and compiler-reserved names
    are skipped.  This only chooses which alternative configurations to COMPILE; complexity itself always
    comes from the compiler.  Returns (names, has_conditionals)."""
    names: List[str] = []
    has_cond = False
    defined: Set[str] = set()
    texts: List[str] = []
    for p in paths:
        try:
            t = _strip_comments(Path(p).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        texts.append(t)
        defined.update(_DEFINE.findall(t))
    for t in texts:
        for _kind, rest in _DIRECTIVE.findall(t):
            has_cond = True
            for ident in _IDENT.findall(rest):
                if ident in _RESERVED or ident.startswith("__") or ident in defined or ident in names:
                    continue
                names.append(ident)
    return names[:limit], has_cond


def tested_names(paths: Sequence[str]) -> List[str]:
    """Every identifier that a conditional-compilation directive of these files tests, in order of appearance
    (include guards excluded).  Unlike candidate_macros nothing else is filtered: compiler/target macros such as
    ``__arm__`` or ``__ghs__`` are exactly what must be reported."""
    names: List[str] = []
    texts: List[str] = []
    guards: Set[str] = set()
    for p in paths:
        try:
            t = _strip_comments(Path(p).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        texts.append(t)
        for m in re.finditer(r"^[ \t]*#[ \t]*ifndef[ \t]+(\w+)[ \t]*\n[ \t]*#[ \t]*define[ \t]+\1\b", t, re.M):
            guards.add(m.group(1))
    for t in texts:
        for _kind, rest in _DIRECTIVE.findall(t):
            for ident in _IDENT.findall(rest):
                if ident in _RESERVED or ident in guards or ident in names or ident.isdigit():
                    continue
                names.append(ident)
    return names


class ComplexityEngine:
    name = ENGINE_NAME
    supported_languages = (Language.C, Language.CPP)

    def __init__(self, parser: Optional[Callable[..., cb.UnitResult]] = None, *, metadata_targets=None) -> None:
        """``parser`` replaces :func:`clang_backend.parse_unit` (adapter tests only)."""
        self._parser = parser
        # Display-path/language/signature identities. None retains the original full mode.
        self._metadata_targets = None if metadata_targets is None else frozenset(metadata_targets)
        if parser is None:
            try:
                cb.ensure_runtime()
            except cb.ClangUnavailableError as exc:
                raise EngineUnavailableError(str(exc)) from exc
        self._reset()

    def _reset(self) -> None:
        self._build = bc.BuildSettings()
        self._selected: Dict[str, StagedFile] = {}
        self._all_real: List[str] = []
        self._display_of: Dict[str, str] = {}
        self._acc: Dict[str, _FileAcc] = {}
        self._cache: Dict[Tuple[str, str, Tuple[str, ...]], cb.UnitResult] = {}
        self._covered: Set[str] = set()
        self._project_notes: List[str] = []
        self._ready = False
        self._lines_cache = {}
        self._stub_dir = getattr(self, "_stub_dir", None)

    @property
    def version(self) -> str:
        try:
            ver = cb.runtime_version().replace("clang version ", "")
        except Exception:  # noqa: BLE001
            ver = "unknown"
        return f"{ENGINE_VERSION} (libclang {ver})"

    # ------------------------------------------------------------------ project level
    def begin_project(self, selected: Sequence[StagedFile], all_files: Optional[Sequence[StagedFile]] = None,
                      build: Optional[bc.BuildSettings] = None) -> None:
        self._reset()
        self._build = build or bc.BuildSettings()
        everything = list(all_files) if all_files is not None else list(selected)
        self._all_real = sorted({_real(f.disk_path) for f in everything})
        self._display_of = {_real(f.disk_path): f.display_path for f in everything}
        self._selected = {_real(f.disk_path): f for f in selected}
        for real, f in self._selected.items():
            self._acc[real] = _FileAcc(f.display_path, f.language.value)
        project = set(self._selected)
        if self._build.compile_db is not None:
            self._project_notes.extend(self._build.compile_db.problems)
        sources = [f for f in selected if Path(f.disk_path).suffix.lower() not in HEADER_SUFFIXES]
        for f in sources:
            self._isolated(f, lambda f=f: self._analyse_source(f, project))
        for real, f in self._selected.items():
            if Path(f.disk_path).suffix.lower() in HEADER_SUFFIXES and real not in self._covered:
                self._isolated(f, lambda f=f: self._analyse_standalone_header(f, project))
        self._ready = True

    def _isolated(self, f: StagedFile, work: Callable[[], None]) -> None:
        """One file's failure is reported on that file and never stops (or hides) the others."""
        try:
            work()
        except Exception as exc:  # noqa: BLE001
            acc = self._acc[_real(f.disk_path)]
            acc.parsed = True
            acc.fatal = f"{type(exc).__name__}: {str(exc)[:200]}"

    def _parse(self, real: str, lang: str, args: Sequence[str], project: Set[str]) -> cb.UnitResult:
        key = (real, lang, tuple(args))
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        if self._parser is not None:
            parse = self._parser
        elif self._metadata_targets is None:
            parse = cb.parse_unit
        else:
            from functools import partial
            # Convert to the exact staged path for this job; never cache native
            # cursor handles between parses or after staging is removed.
            by_display = {display: p for p, display in self._display_of.items()}
            targets = {(by_display[wanted], language, signature)
                       for wanted, language, signature in self._metadata_targets
                       if wanted in by_display}
            prepare = partial(cb.prepare_unit, metadata_targets=targets)
            parse = None
        # Only progressive mode uses diagnostics-first recovery. The public
        # full-metadata path and injected-parser regression contract are retained.
        pending = None
        def attempt(flags):
            nonlocal pending
            if parse is not None:
                return parse(real, lang, flags, project)
            # Release the previous native TU before allocating another one.
            pending = None
            pending = prepare(real, lang, flags, project)
            return pending.result
        extra: List[str] = []
        tried: Set[str] = set()
        unit = None
        for _ in range(MAX_INCLUDE_ROUNDS):
            unit = attempt([*args, *extra])
            if unit.fatal:
                break
            added = False
            for name, includer, line in unit.missing_includes:
                if name in tried:
                    continue
                tried.add(name)
                roots = self._include_roots(name, includer)
                if roots:
                    flag = f"-I{roots[0]}"
                    if flag not in extra:
                        extra.append(flag)
                        added = True
                    if len(roots) > 1:
                        unit.diagnostics.append(cb.RawDiagnostic(
                            includer, 0, line, 1, f"ambiguous include '{name}': several uploaded files match; "
                                                   f"'{self._display_of.get(os.path.join(roots[0], name.lstrip('./')), name)}' was used"))
            if not added:
                break
        assert unit is not None
        remaining = sorted({n for n, _inc, _l in unit.missing_includes}) if not unit.fatal else []
        if remaining:
            # Cannot be found anywhere in the upload: an empty stub lets the parse continue (a missing include
            # is FATAL for Clang and silences all later diagnostics, which would hide damaged functions).
            stub_dir = self._make_stubs(remaining)
            if stub_dir:
                unit = attempt([*args, *extra, f"-idirafter{stub_dir}"])
                # Original reliability checks ran before setting `stubbed`.
                if pending is not None:
                    unit = pending.finish()
                    pending = None
                unit.stubbed = remaining
        if pending is not None:
            unit = pending.finish()
        self._cache[key] = unit
        return unit

    def _make_stubs(self, names: Sequence[str]) -> Optional[str]:
        if self._parser is not None:
            return None
        if self._stub_dir is None:
            self._stub_dir = tempfile.mkdtemp(prefix="utp_stubs_")
            atexit.register(shutil.rmtree, self._stub_dir, True)
        made = False
        for name in names:
            parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".", "..")]
            if not parts:
                continue
            target = os.path.join(self._stub_dir, *parts)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if not os.path.exists(target):
                with open(target, "w", encoding="utf-8") as fh:
                    fh.write("/* empty stub: this header was not found in the upload */\n")
            made = True
        return self._stub_dir if made else None

    def _include_roots(self, name: str, includer: str) -> List[str]:
        """Directories that make ``#include "name"`` resolve to an uploaded file (path-suffix match)."""
        norm = name.replace("\\", "/")
        while norm.startswith("./") or norm.startswith("../"):
            norm = norm.split("/", 1)[1]
        norm = norm.lstrip("/")
        if not norm:
            return []
        suffix = "/" + norm
        roots = [p[: -len(suffix)] for p in self._all_real if p.endswith(suffix)]
        near = os.path.dirname(includer) if includer else ""
        roots.sort(key=lambda r: (0 if near.startswith(r) else 1, len(r)))
        return roots

    # ---- configurations
    def _configs_for(self, real: str, display: str = "") -> List[_Cfg]:
        """Every configuration this file must be analysed under (never silently reduced to one)."""
        notes: List[str] = []
        db = self._build.compile_db
        user_reasons = bc.user_target_reasons(self._build.user_flags)
        if db is not None:
            notes.extend(db.ambiguity_notes(display or self._display_of.get(real, "")))
            configs = db.configs_for(real)
            if configs:
                chosen, selection_notes = self._select(configs, display)
                notes.extend(selection_notes)
                single = len(configs) == 1
                out: List[_Cfg] = []
                for cfg in chosen:
                    label = "build database" if single else cfg.label
                    cfg_notes = list(cfg.notes)
                    out.append(_Cfg(label, [*cfg.args, *self._build.user_flags], bc.BUILD_DB, cfg_notes,
                                    [*cfg.toolchain, *user_reasons], cfg.config_id))
                if len(out) > 0:
                    out[0].notes.extend(notes)
                return out
            if db.entries or db.ambiguous or db.unmatched:
                notes.append("No compile_commands.json entry matches this file")
        if self._build.has_user_flags:
            return [_Cfg("user flags", list(self._build.user_flags), bc.USER_FLAGS, notes, user_reasons, "")]
        return [_Cfg(DEFAULT_LABEL, [], bc.UNKNOWN, notes, [], "")]

    def _select(self, configs: List[bc.DbConfig], display: str) -> Tuple[List[bc.DbConfig], List[str]]:
        """Configuration choice for a file with several: the user's selection, else ALL of them (analysed separately).
        An unknown or ambiguous selection never picks one arbitrarily."""
        if len(configs) == 1:
            return configs, []
        listing = "; ".join(f"{c.config_id} [{c.summary}]" for c in configs[:6]) + ("; ..." if len(configs) > 6 else "")
        wanted = (self._build.config_selection.get(display) or "").strip()
        if wanted:
            exact = [c for c in configs if c.config_id == wanted]
            matches = exact or [c for c in configs if c.config_id.startswith(wanted)]
            if len(matches) == 1:
                return matches, [f"Compilation configuration {matches[0].config_id} was SELECTED by the user; the file has "
                                 f"{len(configs)} configurations ({listing}). The result is for the selected one only."]
            why = "does not exist" if not matches else "matches several"
            return configs, [f"The selected configuration '{wanted}' {why} for this file; nothing was chosen arbitrarily and "
                             f"all {len(configs)} configurations are analysed separately ({listing})."]
        return configs, [f"compile_commands.json contains {len(configs)} different build configurations for this file ({listing}). "
                         f"No configuration was selected, so each is analysed separately; none of them represents the file "
                         f"on its own. Select one in 'Compilation configurations' to analyse only that one."]

    def _analyse_source(self, f: StagedFile, project: Set[str]) -> None:
        real = _real(f.disk_path)
        lang = f.language.value
        acc = self._acc[real]
        started = time.perf_counter()
        for cfg in self._configs_for(real, f.display_path):
            label, args, basis, notes, toolchain = cfg.label, cfg.args, cfg.basis, cfg.notes, cfg.toolchain
            acc.toolchain.extend(toolchain)
            base = self._parse(real, lang, args, project)
            acc.parsed = True
            acc.basis.add(basis)
            acc.warnings.extend(notes)
            if base.fatal:
                acc.fatal = base.fatal
                continue
            self._collect(base, label, f.display_path, basis, project)
            acc.configurations.append(label)
            if basis == bc.UNKNOWN and self._build.explore_configurations:
                involved = [p for p in {real, *[inc for inc, _ in base.includes]} if p in self._all_real]
                names, has_cond = candidate_macros(sorted(involved), self._build.max_macros)
                if has_cond:
                    acc.config_dependent = True
                    variants: List[Tuple[str, List[str]]] = [(f"-D{n}=1", [f"-D{n}=1"]) for n in names]
                    if len(names) > 1:
                        variants.append(("all of " + " ".join(f"-D{n}=1" for n in names), [f"-D{n}=1" for n in names]))
                    for vlabel, vargs in variants:
                        unit = self._parse(real, lang, [*args, *vargs], project)
                        if unit.fatal:
                            acc.warnings.append(f"Configuration {vlabel} could not be parsed")
                            continue
                        self._collect(unit, vlabel, f.display_path, basis, project)
                        acc.configurations.append(vlabel)
            self._inventory_check(real, base, acc)
            self._file_level_warnings(base, acc)
            self._context_checks(real, base, acc, args)
        acc.duration += time.perf_counter() - started

    def _collect(self, unit: cb.UnitResult, label: str, tu_display: str, basis: str, project: Set[str]) -> None:
        self._covered.add(unit.main_file)
        for inc, _src in unit.includes:
            if inc in project:
                self._covered.add(inc)
                a = self._acc.get(inc)
                if a is not None:
                    a.parsed = True
                    a.basis.add(basis)
                    if label not in a.configurations:
                        a.configurations.append(label)
        for fn in unit.functions:
            acc = self._acc.get(fn.file)
            if acc is None:
                continue
            acc.rows.append(_Row(fn, unit.language, label, tu_display, unit.main_file, basis))
            acc.parsed = True
            acc.basis.add(basis)

    def _context_checks(self, real: str, unit: cb.UnitResult, acc: _FileAcc, args: Sequence[str]) -> None:
        """Information the analysis did NOT have: stubbed includes, macros tested but defined nowhere, errors outside
        function bodies.  These make every value of the file unverifiable in a specific way, so they are reported."""
        acc.stubbed = sorted(set(acc.stubbed) | set(unit.stubbed))
        involved = [p for p in {real, *[inc for inc, _ in unit.includes]} if p in self._all_real]
        tested = tested_names(sorted(involved))
        project_defined: Set[str] = set()
        for p in involved:
            try:
                project_defined.update(_DEFINE.findall(_strip_comments(Path(p).read_text(encoding="utf-8", errors="replace"))))
            except OSError:
                pass
        flag_defined = {a[2:].split("=")[0].split("(")[0] for a in args if a.startswith(("-D", "-U"))}   # explicit decisions
        undefined = [n for n in tested if n not in unit.macros_defined and n not in project_defined and n not in flag_defined]
        for p in involved:
            other = self._acc.get(p)
            if other is not None:
                other.undefined_macros = sorted(set(other.undefined_macros) | set(undefined))
                other.stubbed = sorted(set(other.stubbed) | set(unit.stubbed))
                other.toolchain = list(dict.fromkeys([*other.toolchain, *acc.toolchain]))
        acc.undefined_macros = sorted(set(acc.undefined_macros) | set(undefined))
        inside = {(r.fn.file, r.fn.start_offset, r.fn.end_offset) for r in acc.rows}
        acc.error_outside += sum(
            1 for d in unit.diagnostics if d.severity >= 3 and d.file == real and "file not found" not in d.text
            and not any(f == d.file and s <= d.offset <= e for f, s, e in inside))

    def _file_level_warnings(self, unit: cb.UnitResult, acc: _FileAcc) -> None:
        missing = sorted(set(unit.stubbed) | {n for n, inc, _l in unit.missing_includes if not self._include_roots(n, inc)})
        if missing:
            shown = ", ".join(missing[:5]) + (f" (+{len(missing) - 5} more)" if len(missing) > 5 else "")
            acc.warnings.append(
                f"{len(missing)} #include file(s) not found: {shown}. They were treated as empty so the rest could be "
                f"parsed; functions that depend on them are reported with a warning or their complexity is withheld. "
                f"Upload the headers or provide include paths / compile_commands.json")
        for d in unit.diagnostics:
            if d.severity == 1 and d.text.startswith("ambiguous include"):
                acc.warnings.append(d.text)

    def _inventory_check(self, real: str, unit: cb.UnitResult, acc: _FileAcc) -> None:
        """If the compiler reported syntax errors, cross-check the function inventory with the independent
        token-based reader so that functions the front-end could not recognise are reported, never lost."""
        errors = [d for d in unit.diagnostics if d.severity >= 3 and "file not found" not in d.text and d.file == real]
        if not errors or self._parser is not None:
            return
        try:
            from core.complexity.backend import AppBackend
            info = AppBackend().analyze_file(real, cpp=unit.language == "C++")
        except Exception:  # noqa: BLE001 - extra safety net, never a failure source
            return
        spans = [(r.fn.start_line, r.fn.end_line) for r in acc.rows]
        skipped = _lines_of(real, unit.skipped_ranges.get(real, []))
        for raw in getattr(info, "function_list", []) or []:
            name = str(getattr(raw, "name", ""))
            line = int(getattr(raw, "start_line", 0) or 0)
            if "(lambda at line" in name or line == 0:
                continue
            if any(s <= line <= e for s, e in spans) or line in skipped:
                continue
            acc.possibly_missing.append(f"{name} (line {line})")
        if acc.possibly_missing:
            shown = ", ".join(acc.possibly_missing[:5])
            acc.warnings.append(f"Possible function(s) not recognised by the compiler front-end because of syntax "
                                f"errors: {shown}. No complexity could be computed for them")

    def _analyse_standalone_header(self, f: StagedFile, project: Set[str]) -> None:
        real = _real(f.disk_path)
        acc = self._acc[real]
        started = time.perf_counter()
        cfg = self._configs_for(real, f.display_path)[0]
        label, args, basis, notes, toolchain = cfg.label, cfg.args, cfg.basis, cfg.notes, cfg.toolchain
        acc.toolchain.extend(toolchain)
        acc.warnings.extend(notes)
        acc.warnings.append("No uploaded source file includes this header: it was parsed on its own, so macros and "
                            "types normally provided by its includers may be missing")
        langs = [f.language.value]
        other = "C++" if f.language is Language.C else "C"
        if f.header_ambiguous:
            langs.append(other)
        results: Dict[str, cb.UnitResult] = {}
        for lang in langs:
            unit = self._parse(real, lang, args, project)
            results[lang] = unit
            acc.parsed = True
            acc.basis.add(basis)
            if unit.fatal:
                if lang == langs[0]:
                    acc.fatal = unit.fatal
                continue
            self._collect(unit, label, f.display_path, basis, project)
        if len(results) == 2 and all(not u.fatal for u in results.values()):
            a, b = (sorted((x.signature, x.cyclomatic_complexity) for x in results[lg].functions) for lg in langs)
            if a == b:
                acc.warnings.append(f"Ambiguous header: identical results when parsed as {langs[0]} and as {other}; "
                                    f"reported once as {langs[0]}")
                acc.rows = [r for r in acc.rows if r.language == langs[0]]
            else:
                acc.warnings.append(f"Ambiguous header: results differ between {langs[0]} and {other}; both are reported")
        acc.configurations.append(label)
        acc.duration += time.perf_counter() - started

    # ------------------------------------------------------------------ per-file results
    def analyze_file(self, disk_path: Path, display_path: str, language: Language,
                     ) -> Tuple[FileResult, List[FunctionResult]]:
        real = _real(disk_path)
        if not self._ready or real not in self._selected:
            staged = StagedFile(display_path, Path(disk_path), language, size=0)
            self.begin_project([staged], [staged], None)
        acc = self._acc.get(real)
        if acc is None:
            return FileResult(display_path, language.value, AnalysisStatus.FAILED,
                              error="File was not part of the analysed project"), []
        return self._build_results(real, acc, display_path)

    def _build_results(self, real: str, acc: _FileAcc, display: str):
        fr = FileResult(path=display, language=acc.language, status=AnalysisStatus.SUCCESS, duration_s=acc.duration)
        if not acc.parsed or (acc.fatal and not acc.rows):
            fr.status = AnalysisStatus.FAILED
            fr.error = (acc.fatal or "The file could not be analysed")[:500]
            fr.warnings = list(dict.fromkeys(acc.warnings))
            return fr, []
        merged = self._merge_rows(acc)
        functions = self._to_results(display, merged, acc, real)
        fr.function_count = len(functions)
        fr.build_basis = self._basis_text(acc)
        fr.configurations = list(dict.fromkeys(acc.configurations))
        sha_from_fn = next((f.source_metadata.file_sha256 for f in functions if f.source_metadata and f.source_metadata.file_sha256), None)
        if sha_from_fn is not None:
            fr.source_sha256 = sha_from_fn
        elif real and Path(real).is_file():
            fr.source_sha256 = compute_file_sha256(real)[0]
        warnings = list(acc.warnings)
        if acc.fatal:
            warnings.append(acc.fatal)
        if acc.config_dependent and bc.UNKNOWN in acc.basis:
            n = len(fr.configurations)
            warnings.append(
                f"Build configuration unknown and conditional compilation is present: results are for the default "
                f"configuration plus {n - 1} explored alternative(s) ({', '.join(fr.configurations[1:4])}"
                f"{'...' if n > 4 else ''}); they are not the result of the real build. Provide compile_commands.json "
                f"or compiler flags for a build-specific result")
        warnings.extend(self._context_warnings(acc))
        warnings.extend(self._project_notes)
        fr.warnings = list(dict.fromkeys(warnings))
        if any(f.ccn is None for f in functions) or acc.possibly_missing:
            fr.status = AnalysisStatus.PARTIAL
        elif fr.warnings or any(f.analysis_status is AnalysisStatus.WARNING for f in functions):
            fr.status = AnalysisStatus.WARNING
        if not functions and fr.status is AnalysisStatus.SUCCESS:
            try:
                text = Path(real).read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            if text.strip():
                fr.warnings.append("No function definitions were found in this file for the analysed configuration "
                                   "(declarations only, or all code is inactive)")
                fr.status = AnalysisStatus.WARNING
        return fr, functions

    @staticmethod
    def _split_undefined(names: Sequence[str]) -> Tuple[List[str], List[str]]:
        reserved = [n for n in names if n.startswith("_")]
        return reserved, [n for n in names if not n.startswith("_")]

    def _context_warnings(self, acc: _FileAcc) -> List[str]:
        out: List[str] = []
        if acc.toolchain:
            out.append("Toolchain/target NOT reproduced: " + "; ".join(acc.toolchain) + ". The values are not build-specific "
                       "(see docs/EMBEDDED_COMPILERS.md).")
        reserved, ordinary = self._split_undefined(acc.undefined_macros)
        if reserved:
            out.append(f"Conditional compilation tests compiler/target macro(s) {', '.join(reserved[:6])} that are not defined "
                       f"in this analysis (Clang on the host target, your flags): the branches selected here follow Clang, "
                       f"not your compiler/target; supply the macros with -D (from your compiler's predefined list) for a "
                       f"meaningful result.")
        if ordinary:
            out.append(f"Conditional compilation tests macro(s) {', '.join(ordinary[:6])}"
                       f"{'...' if len(ordinary) > 6 else ''} that are defined nowhere in the analysed context (sources, "
                       f"analysed headers, flags). They count as undefined here; if your build defines them (command line or "
                       f"a header that is missing) the compiled code and the values differ.")
        if acc.error_outside:
            out.append(f"{acc.error_outside} compiler error(s) outside function bodies (declarations, preprocessing): the syntax "
                       f"tree around them may be incomplete; functions near them are checked individually.")
        return out

    def _function_context_warnings(self, real: str, acc: _FileAcc, fn) -> List[str]:
        out: List[str] = []
        if acc.toolchain:
            out.append("Toolchain/target not reproduced (" + "; ".join(acc.toolchain[:3]) + ("; ..." if len(acc.toolchain) > 3 else "")
                       + "): value is not build-specific")
        if acc.stubbed:
            out.append("Include(s) not found and treated as empty (" + ", ".join(acc.stubbed[:4]) + "): macros and settings "
                       "they define are unknown, so decisions hidden in macros and the active #if branches cannot be verified")
        if acc.undefined_macros:
            hit = self._dependent_macros(self._file_lines(real), fn.start_line, fn.end_line, set(acc.undefined_macros))
            if hit:
                out.append(f"The active code of this function depends on macro(s) {', '.join(hit[:4])} that are undefined in "
                           f"the analysed context")
        return out

    @staticmethod
    def _dependent_macros(lines: Sequence[str], start: int, end: int, names: Set[str]) -> List[str]:
        """Names (from ``names``) tested by a conditional that is open at the function's first line or appears inside it."""
        stack: List[Set[str]] = []
        found: Set[str] = set()
        cont = False
        for n, raw in enumerate(lines[:end], start=1):
            text = raw.strip()
            was_cont = cont
            cont = text.endswith("\\")
            m = re.match(r"#\s*(if|ifdef|ifndef|elif|else|endif)\b(.*)", text) if not was_cont else None
            if not m:
                continue
            kind, rest = m.group(1), re.sub(r"//.*|/\*.*?\*/", "", m.group(2))
            ids = {i for i in _IDENT.findall(rest) if i in names}
            if kind in ("if", "ifdef", "ifndef"):
                stack.append(ids)
            elif kind == "elif" and stack:
                stack[-1] = stack[-1] | ids
            elif kind == "endif" and stack:
                stack.pop()
            if n >= start:
                found |= ids
            if n == start - 1 or n < start:
                pass
        for opened in stack:                      # conditionals still open at the end line enclose (part of) the function
            found |= opened
        return sorted(found)

    def _file_lines(self, real: str) -> List[str]:
        cache = self.__dict__.setdefault("_lines_cache", {})
        if real not in cache:
            try:
                cache[real] = Path(real).read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                cache[real] = []
        return cache[real]

    @staticmethod
    def _basis_text(acc: _FileAcc) -> str:
        parts = [bc.BASIS_TEXT[b] for b in (bc.BUILD_DB, bc.USER_FLAGS, bc.UNKNOWN) if b in acc.basis]
        return "; ".join(parts) or bc.BASIS_TEXT[bc.UNKNOWN]

    # ---- merging identical results across configurations / translation units
    @staticmethod
    def _identity(r: _Row) -> Tuple:
        return (r.language, r.fn.signature, r.fn.kind, r.fn.parent_name or "")

    def _merge_rows(self, acc: _FileAcc) -> List[Tuple[_Row, List[_Row]]]:
        """[(representative, rows with an identical outcome)] in source order."""
        groups: Dict[Tuple, List[_Row]] = defaultdict(list)
        for r in acc.rows:
            groups[self._identity(r)].append(r)
        out: List[Tuple[_Row, List[_Row]]] = []
        for rows in groups.values():
            by_cfg: Dict[Tuple[str, str], List[_Row]] = defaultdict(list)
            for r in rows:
                by_cfg[(r.label, r.tu)].append(r)       # one identity may occur twice in ONE configuration
            depth = max(len(v) for v in by_cfg.values())
            for ordinal in range(depth):
                picks = [v[ordinal] for v in by_cfg.values() if len(v) > ordinal]
                merged: Dict[Tuple, List[_Row]] = {}
                for r in picks:
                    merged.setdefault((r.fn.cyclomatic_complexity, r.fn.withheld), []).append(r)
                for rs in merged.values():
                    out.append((rs[0], rs))
        out.sort(key=lambda pair: (pair[0].fn.start_offset, -pair[0].fn.end_offset, pair[0].fn.signature))
        return out

    def _to_results(self, display: str, merged: List[Tuple[_Row, List[_Row]]], acc: _FileAcc, real: str = "") -> List[FunctionResult]:
        sigs_of_name: Dict[Tuple[str, str], Set[str]] = defaultdict(set)
        outcomes_of: Dict[Tuple, int] = defaultdict(int)
        for rep, _ in merged:
            sigs_of_name[(rep.language, rep.fn.name)].add(rep.fn.signature)
            outcomes_of[(rep.language, rep.fn.signature, rep.fn.kind, rep.fn.parent_name or "")] += 1
        used_ids: Dict[str, int] = defaultdict(int)
        lambdas_of: Dict[str, int] = defaultdict(int)
        for rep, _ in merged:
            if rep.fn.kind == "lambda" and rep.fn.parent_name:
                lambdas_of[rep.fn.parent_name] += 1
        n_cfg = len(dict.fromkeys(acc.configurations))
        results: List[FunctionResult] = []
        for rep, rows in merged:
            fn = rep.fn
            labels = list(dict.fromkeys(r.label for r in rows))
            tus = list(dict.fromkeys(r.tu for r in rows))
            overloaded = len(sigs_of_name[(rep.language, fn.name)]) > 1
            shown = fn.signature if overloaded else fn.name
            warnings = list(fn.warnings)
            warnings.extend(self._function_context_warnings(real or fn.file, acc, fn))
            notes: List[str] = []
            for macro, n in sorted(fn.macro_decisions.items()):
                notes.append(f"Includes {n} decision(s) expanded from project macro {macro}")
            for macro, n in sorted(fn.external_macro_decisions.items()):
                notes.append(f"Not counted: {n} decision(s) inside system-header macro {macro}")
            if fn.compile_time_decisions:
                notes.append(f"Not counted: {fn.compile_time_decisions} logical operator(s)/?: in compile-time contexts "
                             f"(static_assert, sizeof, requires, ...)")
            if fn.kind == "lambda":
                notes.append("Lambda: its decisions are not part of the enclosing function")
            if lambdas_of.get(fn.name):
                notes.append(f"Contains {lambdas_of[fn.name]} lambda(s) reported as separate entries; their decisions are "
                             f"not included in this value")
            differing = outcomes_of[(rep.language, fn.signature, fn.kind, fn.parent_name or "")] > 1
            if differing:
                warnings.append(f"Configuration-dependent: this function's result differs between build configurations; "
                                f"this row is for '{', '.join(labels)}'")
            elif acc.config_dependent and bc.UNKNOWN in acc.basis and n_cfg > 1:
                notes.append(f"Same result in all {n_cfg} explored configurations (build configuration unknown)")
            if len(tus) > 1:
                notes.append(f"Reached through {len(tus)} translation units ({', '.join(tus[:3])}"
                             f"{'...' if len(tus) > 3 else ''}); identical result")
            elif fn.file != rep.main:
                notes.append(f"Defined in a header; analysed as {rep.language} through {rep.tu}")
            fid = f"{display}|{rep.language}|{fn.signature}"
            if differing or labels[0] not in FIXED_LABELS:
                fid += f"|cfg:{labels[0]}"
            used_ids[fid] += 1
            if used_ids[fid] > 1:
                fid += f"@L{fn.start_line}"
            ccn = fn.cyclomatic_complexity
            if ccn is None and not any("withheld" in w for w in warnings):
                warnings.append("Complexity value not provided by the engine")
            meta_payload = self._extract_function_metadata(fn, display, fid, labels[0])
            cfg_meta: Dict[str, ConfigFunctionMetadata] = {}
            if len(rows) > 1:
                for row in rows:
                    if row.label not in cfg_meta:
                        rm = self._extract_function_metadata(row.fn, display, fid, row.label)
                        cfg_meta[row.label] = ConfigFunctionMetadata(
                            configuration=row.label,
                            usr=rm["usr"],
                            usr_availability=rm["usr_availability"],
                            usr_reason=rm["usr_reason"],
                            parameters_info=rm["parameters_info"],
                            parameters_availability=rm["parameters_availability"],
                            parameters_reason=rm["parameters_reason"],
                            return_type_info=rm["return_type_info"],
                            source_metadata=rm["source_metadata"],
                            branch_facts=rm["branch_facts"],
                            branch_facts_availability=rm["branch_facts_availability"],
                            branch_facts_reason=rm["branch_facts_reason"],
                            call_dependencies=rm["call_dependencies"],
                            call_dependencies_availability=rm["call_dependencies_availability"],
                            call_dependencies_reason=rm["call_dependencies_reason"],
                            variable_dependencies=rm["variable_dependencies"],
                            variable_dependencies_availability=rm["variable_dependencies_availability"],
                            variable_dependencies_reason=rm["variable_dependencies_reason"],
                            type_dependencies=rm["type_dependencies"],
                            type_dependencies_availability=rm["type_dependencies_availability"],
                            type_dependencies_reason=rm["type_dependencies_reason"],
                        )
            results.append(FunctionResult(
                file=display, function=shown, ccn=ccn, language=rep.language, engine=ENGINE_NAME,
                analysis_status=AnalysisStatus.WARNING if warnings else AnalysisStatus.SUCCESS,
                start_line=fn.start_line, end_line=fn.end_line, nloc=fn.nloc, parameters=fn.parameter_count,
                token_count=fn.token_count, long_name=fn.signature, warnings=list(dict.fromkeys(warnings)),
                signature=fn.signature, function_id=fid, configuration=", ".join(labels), kind=fn.kind,
                notes=list(dict.fromkeys(notes)),
                usr=meta_payload["usr"],
                usr_availability=meta_payload["usr_availability"],
                usr_reason=meta_payload["usr_reason"],
                parameters_info=meta_payload["parameters_info"],
                parameters_availability=meta_payload["parameters_availability"],
                parameters_reason=meta_payload["parameters_reason"],
                return_type_info=meta_payload["return_type_info"],
                source_metadata=meta_payload["source_metadata"],
                configuration_metadata=cfg_meta,
                branch_facts=meta_payload["branch_facts"],
                branch_facts_availability=meta_payload["branch_facts_availability"],
                branch_facts_reason=meta_payload["branch_facts_reason"],
                call_dependencies=meta_payload["call_dependencies"],
                call_dependencies_availability=meta_payload["call_dependencies_availability"],
                call_dependencies_reason=meta_payload["call_dependencies_reason"],
                variable_dependencies=meta_payload["variable_dependencies"],
                variable_dependencies_availability=meta_payload["variable_dependencies_availability"],
                variable_dependencies_reason=meta_payload["variable_dependencies_reason"],
                type_dependencies=meta_payload["type_dependencies"],
                type_dependencies_availability=meta_payload["type_dependencies_availability"],
                type_dependencies_reason=meta_payload["type_dependencies_reason"]))
        return results

    @staticmethod
    def _rebase_range(rng: Optional[SourceRangeInfo], display: str) -> Optional[SourceRangeInfo]:
        if rng is None or rng.file is None or rng.file == display:
            return rng
        return replace(rng, file=display)

    def _extract_function_metadata(self, fn: cb.RawFunction, display: str,
                                   function_id: str = "", config_label: str = "") -> Dict[str, Any]:
        meta = getattr(fn, "metadata", None)
        if meta is not None:
            src_meta = meta.source_metadata
            if src_meta is not None:
                src_meta = replace(
                    src_meta,
                    declaration_range=self._rebase_range(src_meta.declaration_range, display),
                    body_range=self._rebase_range(src_meta.body_range, display),
                )
            params = [
                replace(p, source_range=self._rebase_range(p.source_range, display))
                for p in meta.parameters_info
            ]
            branches = [
                replace(
                    b,
                    function_id=function_id or b.function_id,
                    configuration=config_label or b.configuration,
                    source_range=self._rebase_range(b.source_range, display),
                    body_range=self._rebase_range(b.body_range, display),
                    condition=(replace(b.condition, source_range=self._rebase_range(b.condition.source_range, display))
                               if b.condition is not None else None),
                )
                for b in meta.branch_facts
            ]
            calls = [
                replace(
                    c,
                    caller_function_id=function_id or c.caller_function_id,
                    configuration=config_label or c.configuration,
                    source_range=self._rebase_range(c.source_range, display),
                )
                for c in meta.call_dependencies
            ]
            var_deps = [
                replace(
                    v,
                    function_id=function_id or v.function_id,
                    configuration=config_label or v.configuration,
                    declaration=replace(
                        v.declaration,
                        declaration_range=self._rebase_range(v.declaration.declaration_range, display),
                    ),
                    references=[
                        replace(r, source_range=self._rebase_range(r.source_range, display))
                        for r in v.references
                    ],
                )
                for v in meta.variable_dependencies
            ]
            type_deps = [
                replace(
                    t,
                    function_id=function_id or t.function_id,
                    configuration=config_label or t.configuration,
                    declaration_range=self._rebase_range(t.declaration_range, display),
                    references=[
                        replace(r, source_range=self._rebase_range(r.source_range, display))
                        for r in t.references
                    ],
                )
                for t in meta.type_dependencies
            ]
            return {
                "usr": meta.usr,
                "usr_availability": meta.usr_availability,
                "usr_reason": meta.usr_reason,
                "parameters_info": params,
                "parameters_availability": meta.parameters_availability,
                "parameters_reason": meta.parameters_reason,
                "return_type_info": meta.return_type_info,
                "source_metadata": src_meta,
                "branch_facts": branches,
                "branch_facts_availability": meta.branch_facts_availability,
                "branch_facts_reason": meta.branch_facts_reason,
                "call_dependencies": calls,
                "call_dependencies_availability": meta.call_dependencies_availability,
                "call_dependencies_reason": meta.call_dependencies_reason,
                "variable_dependencies": var_deps,
                "variable_dependencies_availability": meta.variable_dependencies_availability,
                "variable_dependencies_reason": meta.variable_dependencies_reason,
                "type_dependencies": type_deps,
                "type_dependencies_availability": meta.type_dependencies_availability,
                "type_dependencies_reason": meta.type_dependencies_reason,
            }
        # Fallback for mock RawFunction objects (unit tests without a real Clang TU)
        usr_val = fn.usr or None
        ret_info = (
            ReturnTypeInfo(type_category="not_applicable", availability=MetadataAvailability.NOT_APPLICABLE,
                           reason=f"Return type is not applicable to {fn.kind}s")
            if fn.kind in ("constructor", "destructor")
            else (ReturnTypeInfo(type_spelling=fn.return_type, availability=MetadataAvailability.PARTIAL,
                                 reason="Only raw return type spelling was available")
                  if fn.return_type else ReturnTypeInfo(availability=MetadataAvailability.UNAVAILABLE,
                                                        reason="Return type not provided"))
        )
        decl_range = SourceRangeInfo(
            file=display, start_line=fn.start_line, end_line=fn.end_line,
            start_col=fn.start_col, start_offset=fn.start_offset, end_offset=fn.end_offset,
            availability=MetadataAvailability.PARTIAL if fn.end_offset else MetadataAvailability.UNAVAILABLE,
        )
        return {
            "usr": usr_val,
            "usr_availability": MetadataAvailability.AVAILABLE if usr_val else MetadataAvailability.UNAVAILABLE,
            "usr_reason": None if usr_val else "Clang did not produce a USR for this entity",
            "parameters_info": [],
            "parameters_availability": MetadataAvailability.UNAVAILABLE,
            "parameters_reason": "Structured parameter metadata requires compiler AST collection",
            "return_type_info": ret_info,
            "source_metadata": SourceMetadata(declaration_range=decl_range),
            "branch_facts": [],
            "branch_facts_availability": MetadataAvailability.UNAVAILABLE,
            "branch_facts_reason": "Branch metadata requires compiler AST collection",
            "call_dependencies": [],
            "call_dependencies_availability": MetadataAvailability.UNAVAILABLE,
            "call_dependencies_reason": "Call metadata requires compiler AST collection",
            "variable_dependencies": [],
            "variable_dependencies_availability": MetadataAvailability.UNAVAILABLE,
            "variable_dependencies_reason": "Variable metadata requires compiler AST collection",
            "type_dependencies": [],
            "type_dependencies_availability": MetadataAvailability.UNAVAILABLE,
            "type_dependencies_reason": "Type metadata requires compiler AST collection",
        }


def _lines_of(path: str, ranges: Sequence[Tuple[int, int]]) -> Set[int]:
    if not ranges:
        return set()
    try:
        data = Path(path).read_bytes()
    except OSError:
        return set()
    lines: Set[int] = set()
    for s, e in ranges:
        lines.update(range(data.count(b"\n", 0, s) + 1, data.count(b"\n", 0, e) + 2))
    return lines
