# Changelog

## 5.3.0 (Phase 1 v5.3.0: structured C/C++ semantic metadata, ZIP security hardening, Function Inspector, and canonical JSON/Excel/CSV exports)

Release identity: **Phase 1 v5.3.0** (distributed as `unit_testing_platform_phase1_v5.3.0.zip`). Preserves 100% of v5.2.1 cyclomatic complexity values (0 differences across the 157-function golden snapshot).

- **Stage 1 — ZIP Upload Security**: Fixed M-1 (duplicate/colliding ZIP member paths rejected) and M-2 (failed CRC/extraction bytes charged against cumulative extraction budget).
- **Stage 2 — Structured Function Identity & Source Provenance**: Added Clang USR, structured parameter types/qualifiers/defaults/ranges, return types, declaration/body byte offsets, exact original source body, file SHA-256, and per-configuration metadata preservation.
- **Stage 3 / 3B / 3C — Branch/Condition & Call Metadata**: Added structured branch and condition facts with macro provenance, GNU case ranges, and CCN reconciliation status; added function call dependencies with orthogonal dispatch, resolution status, target scope, and definition presence; remediated macro/case-range/call semantics and stabilized performance.
- **Stage 4 — Variable & Type Dependencies**: Added structured variable declarations/references (reads, writes, condition uses, storage scopes, ownership) and type dependencies (typedef/canonical chains, pointers/arrays/templates/base classes).
- **Stage 5 — Unified Function Inspector & Complete Exports**: Added 10-tab Function Inspector in the Streamlit dashboard, canonical JSON export (`schema_version = "1.0.0"`), 7 structured metadata worksheets in Excel (with 32,767-char truncation flagging), and backward-compatible CSV metadata columns.

## 5.2.1 (Phase 1 v5.2.1: three approved corrections; no change to the complexity engine)

Release identity: this is **Phase 1 v5.2.1**. The previous release was distributed as `unit_testing_platform_phase1_v5.2.zip`; its newest entry below is headed
"Phase 1 final, revision 3.1" (the entries below this one use the older "revision" labels and "v5" for the architecture generation).

| # | Defect in v5.2 | Correction | Files |
|---|---|---|---|
| 1 | A `compile_commands.json` ZIP member was extracted by its own branch that ran **before** the compression-ratio and cumulative-size checks: only a per-file cap equal to the upload limit applied, every copy of the file was written, and none counted towards the extracted-size total (a ~130 KB ZIP wrote ~125.8 MB against a 3 MB limit in the audit's scaled proof of concept) | every member, compile databases included, now goes through one streaming routine: per-file size, compression ratio and cumulative extracted size are checked on the bytes actually decompressed **before** each chunk is written; the partial file is removed and extraction stops when the cumulative limit is hit; only the first compile database is extracted (later ones are not written; the existing "only the first is used" message is kept); the workspace is removed if staging fails unexpectedly. Path-traversal, absolute-path, symlink, encryption and ignored-directory checks are unchanged and still run first | `services/source_upload.py` |
| 2 | The Clang oracle ran `clang --analyze` in the project root, which writes `<source>.plist` there (`conv.plist`, `core.plist` ended up in the release ZIP) | root cause: the oracle now writes its report, via an absolute `-o` path, into a private temporary directory that is deleted afterwards (also if the subprocess fails); the working directory is not changed, so relative flags such as `-Iinclude` keep working; secondary safeguards: `*.plist` in `.gitignore`, excluded by `make_distribution.py`, rejected by `verify_distribution.py`; the two stray files were removed | `tests/oracle_clang_cfg.py`, `.gitignore`, `scripts/make_distribution.py`, `scripts/verify_distribution.py` |
| 3 | The archive was named v5.2, the README said "v5" and the newest changelog entry said "revision 3.1" | one identity, **5.2.1**, stated in the README, this changelog and the archive name; no version constant or version file was added | `README.md`, `CHANGELOG.md` |

Regression tests: `tests/test_upload_security.py` (compile-database limits), `tests/test_clang_oracle_outputs.py` (no `.plist` in the project tree), `tests/test_distribution.py` (`.plist` excluded and rejected).
The limit for a compile database inside a ZIP is still the per-file upload limit (`UTP_MAX_UPLOAD_MB`); the ratio limit (`UTP_MAX_ZIP_RATIO`) and the cumulative limit (`UTP_MAX_EXTRACTED_MB`) now apply to it as well.
Counting rules, complexity values, thresholds, exports and Excel import are unchanged.

## Phase 1 final, revision 3.1 (completion of the compilation-database work)

Items that revision 3 left open and are now completed:

* **Ambiguous commands can be resolved by the tester** (UI picker / `BuildSettings.command_assignments`): applied only to the chosen candidate, reported as *ASSIGNED by the user*;
  an assignment to a non-candidate is ignored and reported. Needed e.g. for several uploaded archives with the same layout. (`build_config.py`, `project_processor.py`, `ui/complexity_analysis.py`)
* **Link containment:** an include directory that maps into the upload but resolves through a link to a place outside it is refused. (`build_config.py`)
* Tests for archives with identical layouts, a wrapper folder inside the ZIP, assignment (backend, result, UI), invalid assignment and link containment.


## Phase 1 final, revision 3 (compilation-database findings F-01, F-02, F-03)

Reproduced on the actual v5 code first (see `tests/test_compile_db_findings.py`), then corrected without changing the architecture:

| Finding | Defect in v5 | Correction | Files |
|---|---|---|---|
| F-01 | `db.entries[real_path] = DbEntry(...)`: a second command for the same file **overwrote** the first (only the last configuration was analysed, silently) | `CompileDb.entries` holds **all** commands (`DbEntry`: directory, arguments, output, flags, compiler, position); parse-equivalent commands form a `DbConfig` with a stable `cfg-xxxxxxxx` id; exact duplicates merged on purpose and counted; all configurations analysed separately by default with a warning, or one **selected** (UI picker / `BuildSettings.config_selection`); unknown/ambiguous selection never picks one | `core/complexity/build_config.py`, `core/complexity/engine.py`, `services/project_processor.py`, `ui/complexity_analysis.py` |
| F-02 | longest-common-suffix matching: with ties (e.g. `src/main.c` in two modules) the first iterated file silently received the flags; relative paths ignored `directory` quirks; Windows paths unsupported | deterministic matching: normalisation (relative + `directory`, `..`, backslashes, drive letters, case), inferred root mapping applied exactly, unique-suffix rule, bare-name matches rejected, **ties reported as ambiguous with NO flags applied** | `build_config.py` |
| F-03 | `_remap()` accepted **any** absolute directory that exists on the analysis machine, and resolved relative paths against the **application's working directory** when `directory` was missing | policy: only the upload, recognised system include locations and `UTP_ALLOWED_INCLUDE_ROOTS`; relative paths only via the command's `directory`; every refused path is reported per file with the reason | `build_config.py` (`remap_path`) |
| side finding | the source file argument of a command (e.g. `/project/src/controller.c`) was reported as an "ignored build flag" | recognised as the source argument | `build_config.py` |

Behaviour for a single configuration per file is unchanged (label `build database`, same values). Counting rules, thresholds, exports and Excel import are unchanged.
The task text for F-02 (item 4 onward) and F-03 was truncated in the request; the corrections follow the visible requirements and the audit pointers (see the delivery note).

## Phase 1 final, revision 2 (audit follow-up)

Corrections made only where the audit demonstrated a defect or an over-claim:

| Finding | Change | Files |
|---|---|---|
| A name used like a function/value/type but undeclared may be a macro from a missing header: the old rule kept the (possibly understated) value with a warning | now **withheld**, with the syntax-tree lower bound in the message | `clang_backend.py` |
| Stub for a missing header marked only the functions that had compiler errors | **every** function of a translation unit with a missing header carries a warning; file lists the headers | `engine.py` |
| Macros tested by `#if/#ifdef` but defined nowhere (incl. compiler/target macros such as `__arm__`, `__ghs__`) were silently treated as undefined | reported on the file and on each dependent function (open conditional stack); `-D`/`-U` is a decision and removes the warning | `engine.py` |
| `compile_commands.json` basis text suggested a build-specific result although Clang on the host was used; foreign compiler/target flags were only listed | basis text says "applied with Clang on the host target"; foreign compiler or target flag -> file *Warning* and every function *Analysis Warning*; cosmetic ignored flags (`-O2`, `-Wall`) no longer downgrade a file | `build_config.py`, `engine.py`, `project_processor.py` |
| `--target=`/`-m*` could not be used even deliberately | accepted **only in the user's flag box**, labelled "Clang's model of that target"; never from a compile database | `build_config.py` |
| Defect: the `if` in a `#if` directive line inside a function was counted by the reliability check, giving false "understated" warnings (and false withholds in functions with errors) | directive lines excluded | `clang_backend.py` |
| Compiler errors outside function bodies were not reported | file warning | `engine.py` |
| libclang provenance (third-party build) | `UTP_LIBCLANG_FILE` selects another libclang (tested with Ubuntu's 18.1.3) | `clang_backend.py` |
| Streamlit licence file missing from the wheel | upstream licence copied verbatim to `third_party/licenses/`; verifier reports the origin | `third_party/licenses/`, `scripts/verify_licensing.py` |
| Missing evidence | Clang-CFG oracle + cross-tool comparison tests; `scripts/compare_with_report.py`; docs `EMBEDDED_COMPILERS.md`, `CONVENTION_COMPARISON.md` | `tests/`, `docs/` |

Unchanged: all counting rules, threshold semantics, UI workflow, exports, Excel import. Test expectations changed only where a stricter rule applies
(the missing-declaration test now expects a withheld value; invalid legacy snippets were made valid); no check was loosened.

## Phase 1 final (v5)

### Architecture
* Complexity values now come from the **Clang front-end (libclang 18.1.1)**: real preprocessing, typed AST, compiler source
  ranges. The v4 token engine no longer produces values. (`docs/ARCHITECTURE_DECISION.md`)

### v4 accuracy issues and what was done
| Issue (v4) | Correction | Files |
|---|---|---|
| Mutually exclusive `#if` branches merged into one function / "union" CCN | one configuration at a time; compile_commands.json, flags, or labelled explored alternatives; never "exact" without a build | `core/complexity/engine.py`, `build_config.py`, `clang_backend.py` |
| Decisions inside macro bodies invisible; macro args counted | expanded code analysed; project macros counted and listed, system macros listed not counted; no double counting | `clang_backend.py` |
| Functions of classes declared inside functions lost | extracted as `f::Local::m` | `clang_backend.py` |
| Trailing C++20 `requires` read as a function called `requires` | compiler delimits functions; requires clauses are compile-time and not counted | `clang_backend.py` |
| `and`/`or` not counted | counted by the compiler's operator kind (C++ only) | `clang_backend.py` |
| `static_assert`, `if constexpr` condition counted like ordinary expressions | compile-time contexts not counted; `if constexpr` itself counts | `clang_backend.py` |
| Fold expressions / reference `&&` classified by token context | fold: one per operator written; reference `&&` is a type | `clang_backend.py` |
| Lambdas at namespace/class scope, in default arguments, in initialiser lists not extracted or misattributed | own entries with owner names | `clang_backend.py` |
| Header language from regex scan incl. inactive branches; one language per header | actual inclusion by the compiler; inactive branches and comments ignored; headers in both contexts analysed in both | `services/header_resolver.py` |
| Header included by many sources duplicated; same-named functions/overloads ambiguous | merged by identical result; distinct results labelled; stable Function ID; overloads displayed with parameter types | `engine.py` |
| Wrong values silently produced when headers are missing | token reconciliation: value withheld when decisions cannot be matched; unresolved includes stubbed; fatal-error suppression handled | `clang_backend.py`, `engine.py` |
| `do { } while (0)` macro idiom counted as a loop | constant-0 condition: not a decision | `clang_backend.py` |

### Behaviour changes users will notice
* Values change for functions that use macros (now higher, = expanded code) and for files with `#if` (now one configuration).
* New file statuses *Partial*/*Unsupported* (enum only), new columns *Signature, Configuration, Function ID, Notes* (appended
  to exports), new *File Status* sheet, *Build basis* in the file table, a *Build configuration* expander, compile_commands.json upload.
* Unchanged: threshold semantics (`complexity >= threshold`, default 1), range filter, Excel import, upload workflow, sample projects.
* New requirement: `libclang==18.1.1` and the machine's C/C++ system headers.

### Tests
* Removed both strict `xfail`s (their limitations are fixed). No test was weakened: snippets that were not valid code now get a compilable
  prelude; expectations that changed for a documented reason say why next to the value.
* New: verification corpus with hand-derived values and an independent GCC-CFG (E-N+2) oracle, project-level accuracy tests,
  embedded-demo test, build-configuration tests (also against `gcc -E`), UI tests for the new workflow.
