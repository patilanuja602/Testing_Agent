# Unit Testing Platform · Phase 1: Cyclomatic Complexity Analysis

A local-only application (Python + Streamlit) that analyses cyclomatic complexity of **C and C++**
code with a **compiler-aware engine (Clang/libclang) running inside the application**, imports existing
Excel complexity reports, applies a single complexity threshold and exports Excel/CSV reports.
Future platform features (test generation, execution, coverage…) are **not** part of this phase.

**Release: Phase 1 v5.3.0** (distributed as `unit_testing_platform_phase1_v5.3.0.zip`; see `CHANGELOG.md`).

Phase 1 final (v5): the token-based engine of v4 was replaced by a compiler front-end because a token reader cannot know
macros, active preprocessor branches, `&&` roles, templates or function boundaries. Everything runs locally; nothing is
sent anywhere; no cloud service or LLM is involved. Read `docs/ARCHITECTURE_DECISION.md` (why), `docs/COUNTING_CONVENTION.md`
(exactly what is counted), `docs/BUILD_CONFIGURATION.md` (which code the compiler sees) and `docs/KNOWN_LIMITATIONS.md`.

**Green Hills (GHS) and other embedded compilers are NOT verified.** The analysis is always Clang on the host target; foreign compiler/target
flags are listed and warned, never silently translated (`docs/EMBEDDED_COMPILERS.md`). Counting decisions that need stakeholder sign-off are listed in
`docs/CONVENTION_COMPARISON.md`.

**Principle: a wrong complexity value is worse than no value.** When the compiler cannot parse a function reliably its
value is *withheld* (empty, status *Analysis Warning*) with the reason; it is never guessed. A result is never presented as
"the real build" unless `compile_commands.json` was used.

## Architecture

```
Unit Testing Platform (Streamlit UI: ui/, app.py)
   │  services/project_processor.py  → core/analyzer.py (per-file orchestration, per-file failure isolation)
   ▼
Cyclomatic Complexity Module ........ core/complexity/
   │   engine.py         ComplexityEngine: translation units, configurations, header contexts, identity, status
   │   build_config.py   compile_commands.json, user flags, include handling
   │   clang_backend.py  libclang: AST decision counting, macro attribution, reliability check (token reconciliation)
   ▼
Compiler front-end .................. libclang 18.1.1 (pip), headers of the local machine
   ▼
Function-level results .............. models.analysis_result.FunctionResult / FileResult
   ▼
Result processing ................... core/result_normalizer.py
   ▼
Threshold management ................ core/threshold_manager.py  (complexity >= threshold, implemented once)
   ▼
Report generation / dashboard ....... services/report_generator.py, ui/dashboard.py
```

`third_party/lizard/` (vendored Lizard 1.24.3, MIT) is kept with its licence files; it is no longer a source of complexity
values. It is used for (a) the differential test against upstream and (b) a second opinion on the function *inventory* of files
with syntax errors. Only `core/complexity` imports `third_party`.

## Features (Phase 1)

* Upload single `.c/.h/.cpp/.cc/.cxx/.hpp/.hh/.hxx` files, several files, or a ZIP project
  (directory structure preserved, duplicate file names handled, unrelated files ignored and listed).
* Confirm which files to analyse, choose languages, optionally enter compiler flags, run the analysis. A
  `compile_commands.json` in the ZIP (or uploaded next to the sources) supplies per-file build flags.
* Function table: file, function, start/end line, CCN, non-comment LOC, parameters, status,
  language, engine, analysis status, **configuration**, **function ID**, notes — with search, sorting, and filters (language, file,
  status, complexity range) plus a per-function detail view (signature, kind, notes such as macro contributions).
  Overloads are displayed with their parameter types (`Calculator::add(int, int)` vs `Calculator::add(double, double)`);
  every function has a stable *Function ID* (`file | language | signature [| configuration]`).
* Threshold: one input in the sidebar (*Enter Complexity Threshold*, any positive integer, default **1**).
  The rule is fixed and not selectable: **complexity >= threshold → Exceeds Threshold**. It is implemented once in
  `core/threshold_manager.py` and used by source analysis, Excel import, the dashboard and both exports.
  With the default of 1 every function is flagged, because the lowest possible complexity is 1.
* Excel import (`.xlsx`): sheet selection, header-row detection, automatic column detection,
  manual mapping, validation, normalisation; original rows preserved.
* Reports: Excel (Summary, Function Details, Threshold Violations, Analysis Warnings, **File Status**,
  Skipped Files, Configuration, plus Imported Original Data for imports) and CSV. The columns *Signature, Configuration,
  Function ID, Notes* were **appended** after the v4 columns (in the CSV after *Threshold*); existing columns keep their positions.
* Per file a status: *Successful*, *Warning*, *Partial* (some value withheld), *Failed*; plus the build basis it was analysed under.

## Install and run (Ubuntu Linux, Python 3.10+)

```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-pip build-essential   # build-essential: C/C++ system headers + compiler builtin headers
cd unit_testing_platform
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
python -c "from core.complexity import ComplexityEngine; print(ComplexityEngine().version)"   # prints 2.0.0 (libclang 18.1.1)
streamlit run app.py                                 # opens http://127.0.0.1:8501
```

`pip` installs `libclang==18.1.1` (the compiler front-end, ~64 MB native library, Apache-2.0 with LLVM exceptions), Streamlit,
pandas, openpyxl and pytest (and their dependencies). The C/C++ system headers come from the machine (`build-essential`); if
they are missing, functions are reported with warnings/withheld values (never a fake success). The app binds to `127.0.0.1` and Streamlit usage
statistics are disabled (`.streamlit/config.toml`). Nothing is sent over the network.

### Run the tests

```bash
source venv/bin/activate
pytest -q
```

With `requirements.txt` installed and `gcc`/`g++` present **nothing is skipped** (`pytest -q -rs` lists skips; the GCC-based oracle
tests skip visibly only if gcc is absent). `tests/test_complexity_integration.py` checks independence (no external analysis package, no
network, no child processes) and licence/provenance guards.

### Comparing with your existing tool
```bash
python scripts/compare_with_report.py REPORT.xlsx SOURCES.zip --flags "-DX=1 -Iinc" --csv diff.csv
```
Prints every difference (not found / different / not in report) with the engine's own notes as the first hint; classify them with
`docs/CONVENTION_COMPARISON.md`. (`sample_reports/` are synthetic samples, not output of your tool.)

### Try it

1. `sample_projects/embedded_demo.zip` → *Complexity Analysis* page. (Regenerate samples with `python scripts/make_samples.py`.)
2. `sample_reports/sample_complexity_report.xlsx` → *Excel Report Analysis* page (illustrative data; has title rows above the header and a "Notes" sheet).
3. `sample_reports/unmapped_headers_report.xlsx` → forces manual column mapping.
4. `sample_reports/no_complexity_column_report.xlsx` → shows the "no complexity values" explanation.

## Counting convention (summary; full table in `docs/COUNTING_CONVENTION.md`)

CCN = `1 + decision points` on the compiler's syntax tree for ONE build configuration (equal to McCabe's `E - N + 2` for
structured code): `if`, loops, every `case` label, `catch`, `?:`, and `&&`/`||`/`and`/`or` **only when Clang resolves them to the
built-in short-circuit operator**. Not counted: `else`, `default`, `try`, `throw`, jumps, `T&&`, overloaded `operator&&`, anything
in a compile-time context (`static_assert`, `if constexpr` condition, `requires`, `sizeof`, ...), `do{}while(0)`. Macros are
expanded (project macros count at the use site and are listed in the notes; system-header macros such as `assert` are not counted but
listed). Lambdas and members of local classes are their own entries. Constructor initialiser lists belong to the constructor.
Only the active preprocessor branch exists. Conventions that differ from other tools/graphs are listed explicitly in the document.

Imported Excel values follow **the originating tool's** convention and are never recalculated.

## Project layout

```
app.py                      Streamlit entry point: page title, navigation (2 pages), sidebar threshold
config.py                   defaults and upload limits (UTP_* env overrides)
core/                       threshold_manager, language_detector, analyzer, result_normalizer
core/complexity/            Cyclomatic Complexity Module: engine.py, clang_backend.py (libclang), build_config.py; legacy token backend (backend.py, reader.py) kept for the cross-checks; the only importer of third_party
third_party/lizard/         vendored Lizard 1.24.3 (third-party, licensed separately; see its README.md); third_party/libclang/ = licence text of the pip-installed libclang
services/                   source_upload (safe ZIP staging), header_resolver (.h language), project_processor, excel_importer, report_generator
models/analysis_result.py   dataclasses/enums shared by every layer
ui/                         dashboard (shared), complexity_analysis, excel_analysis, threshold (sidebar input)
tests/                      pytest suite; tests/corpus/ (verification corpus + hand-derived expected.py), tests/fixtures/ + expected.json, tests/oracle_cfg.py (GCC CFG oracle)
sample_projects/ sample_reports/ scripts/ (incl. compare_with_upstream.py, a developer tool)
LICENSES.md  THIRD_PARTY_NOTICES.md
```

Adding a language later (e.g. Python, whose reader is already bundled but not enabled): follow the numbered
steps at the top of `core/language_detector.py` (extension map, supported list, engine list, fixtures). Replacing/adding an engine: implement the `AnalysisEngine` protocol in `core/analyzer.py`.
Supporting another language in the bundled core means copying that language's reader from the matching
upstream release into `third_party/lizard/lizard_languages/` and documenting it in `MODIFICATIONS.md`.

## Configuration

Environment variables (defaults): `UTP_MAX_UPLOAD_MB=200`, `UTP_MAX_EXTRACTED_MB=500`,
`UTP_MAX_ZIP_MEMBERS=20000`, `UTP_MAX_SOURCE_FILE_MB=5`, `UTP_MAX_ZIP_RATIO=200`, `UTP_MAX_EXCEL_MB=25`.
Streamlit's own cap: `server.maxUploadSize` in `.streamlit/config.toml`.

## Security and privacy design

Uploaded code is never executed or imported.
ZIPs: names sanitised (absolute paths, drive letters, `..`, NUL rejected), final path re-checked,
symlinks/encrypted/nested archives not extracted, only supported files extracted, sizes enforced
while streaming, entry-count/ratio/total-size limits (applied to every extracted member, `compile_commands.json` included; only the first compile database is extracted). Files live in a private temp folder that is
deleted right after analysis (stale folders are purged at start-up). File contents are never logged;
error messages avoid workspace paths. CSV export neutralises spreadsheet formula injection.
SQLite is **not** used in Phase 1 (nothing required persistence).

## Verification

Executed in a Linux x86-64 sandbox (Python 3.12.3, pytest 9.2.0, Streamlit 1.67.0, libclang 18.1.1, GCC 13.3, clang 18.1.3 for the CFG oracle only); **this is not your
development machine**. Results of the v5.2 final run (from a fresh extraction of the delivered ZIP in a new virtual environment; the v5.2.1 corrections are listed in `CHANGELOG.md` and must be re-verified with the same commands):

```
python -m pytest -p no:cacheprovider -rs     # run from the extracted ZIP; header: "UI table rendering: REAL (pyarrow available)"
427 passed, 0 failed, 0 skipped, 0 xfailed, 0 xpassed (427 collected)   [gcc 13.3 and clang-18 18.1.3 installed: oracle tests ran]

python scripts/verify_distribution.py unit_testing_platform_phase1_final.zip --run-tests
147 files ... 427 passed ... RESULT: OK

streamlit run app.py   ->  /_stcore/health: ok (HTTP 200), / : HTTP 200
```

| Area | Evidence |
|---|---|
| Independent corpus | `tests/corpus/`: 61 C/C++ functions (27 C, 34 C++: overloads, constructors/destructors, operators, conversion operators, templates, specialisations, nested/local classes, nested lambdas, lambdas in initialiser lists, macros incl. nested/statement/loop/`do{}while(0)`, `#ifdef`/`#if 0`, `if constexpr`, `requires`, fold, `and`/`or`, structured bindings, goto, multi-line signatures, two functions on one line) + 5 exception functions. Expected inventory, signature, location and CCN were **derived by hand before running the engine** (`tests/corpus/expected.py`, derivation next to each value) |
| Independent oracle | McCabe `E - N + 2` computed from **GCC's CFG dump** (`tests/oracle_cfg.py`): equal for all comparable functions. Where GCC's graph differs the case says why and the difference is asserted exactly (value-context logical expressions: GCC +1) |
| Differential vs Lizard 1.24.3 | all 6 C/C++ golden files: identical except 3 documented value differences and 1 extra lambda entry (`test_complexity_integration.py`) |
| Fixtures (v4, hand-derived) | all 63 C/C++ expectations match (names, start/end lines, CCN); 6 entries were re-derived for the new convention with the derivation recorded in `expected.json` |
| Convention tests | 118 cases (`tests/test_counting_convention.py`); both former strict `xfail`s are now real passing tests |
| Build configuration | `test_preprocessor_configurations.py`: per-configuration hand values AND `gcc -E -P` preprocessed analysis agree; unknown-build output is separate labelled rows |
| Project level | `test_project_accuracy.py`: shared headers, duplicate header names, C+C++ headers, identity, compile_commands.json, include inference, unresolved headers (value withheld), vendor keyword, malformed file, 3,040 functions |
| Compilation database | `test_compile_db_findings.py` (36 tests): ambiguous commands resolvable by the tester, several configurations per file kept and analysed separately or selected, deterministic path matching (ambiguity never guessed), include directories outside the upload never read implicitly; reproduced against v5 first |
| Strict handling | `test_strictness.py`: missing headers, undeclared/macro-like names, undefined macros, foreign toolchain flags, target macros, errors outside functions, GHS-style (illustrative) constructs |
| Clang CFG | `tests/oracle_clang_cfg.py`: Clang's own CFG equals the AST values except documented convention differences (no CFG helper needed) |
| Cross-tool table | `test_convention_comparison.py` -> `docs/CONVENTION_COMPARISON.md` |
| Embedded demo | `test_embedded_demo.py`: 6 functions hand-derived, C part also equal to GCC's CFG |
| UI | 22 tests drive the real application script with Streamlit's `AppTest`; the tables are serialised by the real Arrow path (`UI table rendering: REAL`). No real browser was available |
| Distribution | `scripts/make_distribution.py --out dist/unit_testing_platform_phase1_v5.2.1.zip` + `scripts/verify_distribution.py <zip> --run-tests` (rejects stray `*.plist`); licensing check `scripts/verify_licensing.py` |

Not verified: rendering in a real browser, accuracy on *your* code base and *your* compiler's dialect (IAR/Keil/ARMCC/TI), very large
projects, cross-compiler predefined macros. See `docs/KNOWN_LIMITATIONS.md`.

## Known limitations (full list: `docs/KNOWN_LIMITATIONS.md`)

* Without `compile_commands.json` or flags the build is **unknown**: the default configuration (plus a bounded, heuristic exploration for
  files with conditional compilation) is analysed and labelled as not the real build.
* Analysis runs on the host target; `-m*`/`--target` are ignored (listed); vendor compiler extensions are not supported unless Clang
  accepts them or they are defined away with `-D`.
* Functions that depend on missing headers/types are withheld or flagged; the reliability check is conservative and imperfect.
* Templates are analysed as written (no instantiation); `if constexpr` and fold expressions follow the documented pattern-level convention.
* Python files are reported as unsupported (the vendored reader is kept but not enabled). Objective-C, CUDA, `.ino` are not supported.
* The range/status/search controls are **display filters**: exports always contain every analysed function.
* Excel formulas without cached values read as empty; imported reports are only as reliable as the originating tool.

## Still requires validation on your side

1. Run the app and click through every workflow once in your browser (upload each type, flags, a compile_commands.json, Excel mapping, both exports).
2. Compare the results with your current tool on a real embedded module: macro-heavy code, `#ifdef` blocks, vendor keywords, C++ templates;
   supply your real `compile_commands.json`.
3. Check that the exported Excel/CSV open correctly in your company's Excel version (new columns appended).
4. Complete the licence review in `LICENSES.md` / `THIRD_PARTY_NOTICES.md` (libclang wheel provenance is listed as not verified).
5. Measure analysis time on a representative large project.

## Third-party code and licences

* **libclang 18.1.1** (Apache-2.0 with LLVM Exceptions) is installed by pip, not bundled; its licence text is in `third_party/libclang/LICENSE.TXT`
  (see `THIRD_PARTY_NOTICES.md` for version, hashes and provenance caveat).
* `third_party/lizard/` is a **trimmed copy of Lizard 1.24.3** (4 files with import/registry changes, the rest byte-identical) (© Terry Yin and other contributors,
  MIT licence; Apache-2.0 text also shipped because one upstream file carries that header). It is not original
  code of this project. Notices: `THIRD_PARTY_NOTICES.md`, `third_party/lizard/LICENSE.txt`,
  `third_party/lizard/LICENSE-Apache-2.0.txt`; every change: `third_party/lizard/MODIFICATIONS.md`.
* The application has no Settings page, so the notices are **not** displayed in the user interface; they are delivered as files with the
  application. Keep them with every copy you distribute (see the next point).
* Keep `THIRD_PARTY_NOTICES.md` and `third_party/` with every copy of the application you distribute.
* Dependency/licence register: `LICENSES.md`. Do not delete or edit the vendored licence files or the notice
  comments at the top of modified files.

### Updating or re-checking the bundled core

```bash
python3 -m venv /tmp/cmp-venv && /tmp/cmp-venv/bin/pip install lizard==1.24.3      # throw-away, developer only
/tmp/cmp-venv/bin/python scripts/compare_with_upstream.py [extra files or folders]   # must report 0 differences
```
After a deliberate change to a modified vendored file: document it in `MODIFICATIONS.md`, then run
`python scripts/update_vendor_manifest.py`.
