# Counting convention: comparison with other tools

Source of every number: `tests/test_convention_comparison.py` (re-run on every test run, so this document cannot drift). Inputs:
`tests/convention_examples/conv.c`, `conv.cpp`. Columns: **this** = this engine; **v4** = the previous token-based engine (vendored
Lizard 1.24.3 + `&&` classification); **GCC** = McCabe `E-N+2` on GCC 13's CFG; **Clang** = same on Clang 18's own source-level CFG
(*all blocks, reachable only*).

**The company's existing complexity tool is not in this table.** Its reports/rules were not available. Use
`scripts/compare_with_report.py REPORT.xlsx SOURCES.zip` to produce the same kind of table against it and classify each difference with the
rules below. (The `sample_reports/` files are synthetic samples from v4, not output of your tool.)

| Construct | this | v4 | GCC | Clang | Why they differ |
|---|---|---|---|---|---|
| `for`, `while`, `do-while` | 2 | 2 | 2 | 2,2 | agree |
| `do { } while (0)` | 1 | 2 | 1 | 1,1 | executes once; a token reader counts the keyword |
| `for (;;)` + break-`if` | **3** | 3 | 2 | 2,2 | **DECISION 1.** No condition = no branch in a CFG. This engine counts every loop statement |
| `while (1)` + break-`if` | **3** | 3 | 2 | 2,2 | **DECISION 1** (constant-true condition) |
| `switch` 3 cases + default | 4 | 4 | 4 | 4,4 | one per `case` label |
| `case 1: case 2: case 3:` stacked | 4 | 4 | 2 | 4,4 | each label counts; Clang's CFG agrees, GCC merges the edges |
| `switch` with only `default` | 1 | 1 | 1 | 1,1 | |
| `if (a && b)`, `if (a \|\| b)` | 3 | 3 | 3 | 3,3 | agree |
| `return a && b;` | 2 | 2 | 3 | 2,2 | one per operator; GCC's gimple adds a branch for the materialised value (a GCC artefact; Clang agrees with this engine) |
| `a ? x : y` (side effects) | 2 | 2 | 2 | 2,2 | agree (GCC if-converts trivial ternaries; the corpus avoids them) |
| macro `MIN(a,b)` (project) | 2 | 1 | 2 | 2,2 | expanded code analysed; the token reader cannot see the macro body |
| macro with `if` + `do{}while(0)` | 2 | 1 | 2 | 2,2 | same; wrapper loop adds nothing |
| `assert(x > 0)` | **1** | 1 | 1 | 3,2 | **DECISION 2.** System macro: its `if` is not counted here. Clang's CFG counts it (+1 reachable) |
| `assert(a && b)` | **1** | 2 | 2 | 4,2 | **DECISION 2.** Same; v4 counted the written `&&` |
| `if (0) {...}` / `if (1) {...}` | **2** | 2 | 1 | 1,1 | **DECISION 3.** Constant condition counted syntactically here; CFGs prune the dead edge |
| `#ifdef FEATURE` (undefined) around an `if` | 1 | 2 | 1 | 1,1 | directive is no decision; only the active branch exists; Lizard counts the directive |
| lambda | outer 1 + own entry 2 | same | - | outer 1 | the lambda body is a separate entity everywhere |
| `if constexpr` + inner `if` (template) | **3** | 3 | 2 | 2,2 | **DECISION 4.** Pattern level here; the CFGs describe the instantiation (discarded branch removed) |
| fold `(a && ...)` | 2 | 2 | 4 | - | one per operator written; an instantiation expands per pack element |
| `static_assert(A && B)` | 1 | 2 | 1 | 1,1 | compile-time: not a decision |

## Decisions that need stakeholder sign-off (not engineering choices)
Each is implemented as listed, documented in `COUNTING_CONVENTION.md`, and tested. If the company's tool decides differently, say which.

| # | Question | Current rule | Alternative(s) |
|---|---|---|---|
| 1 | Loops with no or constant-true condition (`for(;;)`, `while(1)`) | +1 (every loop statement) | +0 (CFG-pruned) |
| 2 | `assert` and other **system-header macros** | not counted, listed in the notes | count the expansion (`assert` = +1 when `NDEBUG` is undefined); or count only the written argument operators |
| 3 | Constant conditions (`if (0)`, `if (1)`, `while (0)`) | counted as written (+1) | prune like a CFG (+0) |
| 4 | Templates: `if constexpr` / fold | pattern level as written | per instantiation (needs instantiation list, out of scope) |
| 5 | Stacked `case` labels | each label +1 | one per case body |
| 6 | `do { } while (0)` | +0 (idiom) | +1 |
| 7 | Project macros | expanded, counted at use site | not counted (token-reader behaviour) |

Nothing was forced to match: where a column differs, the row says why.
