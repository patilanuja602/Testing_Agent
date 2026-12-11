# Architecture decision: compiler-aware analysis with libclang

## Problem with the v4 engine
v4 counted decision **tokens** with a trimmed Lizard 1.24.3 plus a classifier for `&&`. A token reader cannot know what a
macro expands to, which `#if` branch is compiled, which `&&` is a reference declarator, where a function really begins, or
what a template/`requires` clause/local class is. v4 documented these as limitations; they are the source of wrong
numbers (all branches merged into one function, macro bodies invisible, `requires` read as a function name, local-class
members lost). Accuracy fixes on a token reader cannot be made complete.

## Options evaluated
| Option | Verdict |
|---|---|
| Keep the token engine and add more heuristics | rejected: cannot become exact (preprocessor, templates, macros) |
| **Clang LibTooling** (C++ helper using `clang::CFG`) | most direct (real CFG), rejected for this deployment: needs LLVM/Clang development libraries and a C++ build per target machine, a distributed native binary of our own, and a build toolchain at install; much heavier to deploy for a Streamlit/pip application. Accuracy gain over the chosen route is small for structured code (see below) |
| **libclang (C API) through the `libclang` PyPI wheel** | **chosen**: one `pip install` ships the native library; in-process; no network; Apache-2.0 with LLVM exceptions; stable C API; gives the real preprocessor, AST, source ranges, the compiler's own operator classification (`clang_getCursorBinaryOperatorKind`), skipped (inactive) ranges and constant evaluation (`clang_Cursor_Evaluate`) |
| GCC plugin / `-fdump-tree-cfg` | used only as an independent **test oracle**, not in the product (gimple lowers `&&` values and ternaries differently) |

## What libclang cannot do, and how that is handled
The C API does not expose `clang::CFG`. CCN is therefore computed from the typed AST by the documented rules
(`COUNTING_CONVENTION.md`), which for structured code equals `E - N + 2` on the source-level CFG. This equivalence is
**tested**, not assumed: 61 corpus functions (plus the embedded demo) are compared with McCabe's `E - N + 2` computed
from GCC's own CFG dump; every difference is listed and explained (loops without condition, `if constexpr`/fold
instantiation, value-context logical expressions).

**Error recovery is lossy.** When headers/types are missing Clang silently drops syntax (measured: a `for` loop whose
declaration uses an unknown type produced *no* decision nodes, without any diagnostic about the loop). So a function with a
front-end error inside it is only trusted if every decision token written in it (`if for while case catch ? || && and or`)
can be matched to an AST decision; otherwise its value is **withheld** (`None`, "Analysis Warning" in the threshold
logic) with the reason. After a *fatal* error (missing `#include`) Clang suppresses later diagnostics, so unresolved includes
are replaced by empty stubs and any remaining fatal error puts later functions under the same strict check.
A function with errors whose decisions all match keeps its value *with a warning*.

## Would a native Clang-CFG helper improve accuracy? (re-evaluated with evidence)
Measured, not assumed: `tests/oracle_clang_cfg.py` runs `clang --analyze -Xclang -analyzer-checker=debug.DumpCFG` (Clang's own source-level
CFG, the graph a LibTooling helper would use) and computes `E - N + 2`.
* **C corpus (27 functions):** Clang's CFG equals the hand-derived/AST value for **26**; the one difference is `for(;;)` (a CFG has no branch for an
  absent condition; documented convention decision 1).
* **C++ corpus:** equal for every function comparable by name, including `return a && b;` (value-context logical expressions: Clang's CFG agrees
  with this engine; GCC's does not). Differences only where the CFG is *per instantiation* (`if constexpr` discarded branch, fold expansion).
* **Convention examples:** differences from the CFGs occur only in the flagged DECISION rows (constant conditions, infinite loops, `assert`,
  `if constexpr`) - these are convention choices that a CFG helper would make *differently by default*, not defects of the AST count.
* **What a CFG helper would add:** dead-code pruning for constant conditions and infinite loops, and the expansion of system macros such as `assert`;
  **what it would lose:** pattern-level template counts (Clang builds CFGs for instantiations only), lambdas as entries with the same naming, the
  compiler-error reliability check, and simple `pip` deployment (LibTooling needs a native build per platform).
**Conclusion:** the AST implementation provides sufficient information for the required calculation; a CFG helper gives no accuracy improvement
on structured code, so none was implemented. If stakeholders choose "CFG-pruned" for decisions 1/3 or "count assert" for decision 2, these are small
changes to the AST rules, not a reason for a native helper. (The comparison used Ubuntu's clang 18.1.3; the application uses the pip libclang 18.1.1.)

## Local deployment, dependencies, licensing
* In-process; no subprocess, no network at run time (enforced by `test_runs_with_external_package_blocked_...`).
* New runtime dependency: `libclang==18.1.1` (Python bindings + native `libclang.so`, LLVM 18.1.1) from PyPI; see `LICENSES.md`
  and `THIRD_PARTY_NOTICES.md`. The ZIP itself contains no native binary; `pip install -r requirements.txt` installs it.
* System requirement: C/C++ standard library headers (`build-essential`/`libc6-dev`, `libstdc++-dev`) and a compiler
  installation that provides the builtin headers (`stddef.h`...). Missing headers give warnings/withheld values, never fake success.
* The vendored Lizard core stays (licence files, notices, upstream-equality tests). It is used only as an *independent
  second opinion on the function inventory* of files with syntax errors, never for CCN values, and as the reference of the
  differential test.

## Performance (measured in the review sandbox, single process)
Parsing dominates: about 0.05 s for a C file with a few system headers; about 1.4 s per C++ file that includes
`<vector> <string> <map> <algorithm> <functional> <memory>` (five such files with 200 functions each: 7.2 s). 3,040
functions in 42 plain C files: 6.7 s. Identical parses (same file, language and flags) are cached within a run; files are processed
sequentially. Not measured on very large industrial code bases: see `KNOWN_LIMITATIONS.md`.
