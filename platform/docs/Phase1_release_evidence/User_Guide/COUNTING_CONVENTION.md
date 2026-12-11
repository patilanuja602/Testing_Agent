# Counting convention (Phase 1)

**CCN = 1 + number of decision points in the function's own control flow**, computed on the compiler's
syntax tree for ONE concrete build configuration. For structured code this equals McCabe's `E - N + 2` on the
function's source-level control-flow graph (single entry, single exit). The compiler (libclang 18) decides what is
a decision; no token text is counted.

## What counts

| Construct | Adds | Notes |
|---|---|---|
| `if` | 1 | `else if` is an `if` inside the `else`: 1. `else` adds 0 |
| `for`, range-`for`, `while` | 1 | every loop statement counts, also with an absent or constant-true condition (`for(;;)`, `while(1)`): documented deviation from a pruned CFG, see below |
| `do ... while (cond)` | 1 | **0** when `cond` is a constant 0/false: `do { ... } while (0)` runs its body once, so it is not a loop (the standard macro idiom) |
| `case` label | 1 per label | stacked labels (`case 1: case 2:`) count 2; `default` adds 0; GNU case ranges count 1 |
| `?:` (also GNU `a ?: b`) | 1 | |
| `&&`, `\|\|`, `and`, `or` | 1 each | only when Clang resolves the operator to the **built-in short-circuit** operator. An overloaded `operator&&` is a call (0); `T&&` is a type (0); `&&label` is no operator |
| `catch` (incl. `catch (...)`) | 1 each | `try` and `throw` add 0. Function-try-blocks work the same. SEH `__except` is counted by the code but untested (not available on this platform) |
| Fold expression `(a && ...)` | 1 per logical operator written | `(x && ... && y)` = 2. Pack size is unknown at definition |
| `if constexpr` | 1 | counted as written in the template (pattern level), see below |
| `goto`, `break`, `continue`, `return` | 0 | structured jumps do not add predicates |

## What does NOT count (compile-time contexts)

`&&`, `||` and `?:` inside constant-evaluated contexts are not runtime decisions and add 0: `static_assert`, the
condition of `if constexpr`, `sizeof`/`alignof`/`noexcept(...)`/`decltype`, `requires` clauses/expressions,
`constexpr`/`constinit` variable initialisers, `case` label expressions, template arguments, array bounds. They are
listed in the function's notes ("Not counted: N ...").

Not part of the function: the signature (default arguments, `requires`, `noexcept(...)`, trailing return type).
Constructor member-initialiser lists **are** part of the constructor (they run when it runs).

## Functions, lambdas, templates

* A lambda is its own entry `outer::(lambda at line N)`; nested lambdas nest in the name. Its decisions are not
  added to the enclosing function (which carries a note). Lambdas in constructor initialiser lists, default
  arguments, namespace-scope and class-scope initialisers are entries too. An init-capture expression
  (`[x = a ? 1 : 2]`) belongs to the enclosing function.
* Member functions of classes declared inside a function are their own entries (`f::Local::m`).
* Templates are analysed **as written** (the pattern). Instantiations are not analysed. For `if constexpr` this means
  the pattern counts the `if constexpr` and both branches' decisions; one instantiation executes fewer. Explicit
  specialisations are separate entries (`max_of<long>(long, long)`). Class-template members carry the class
  template arguments (`Box<T>::get() const`).
* Defaulted/deleted/declared-only functions have no body and no entry.

## Macros

The analysis sees the **expanded** code. A decision produced by a **project macro** (defined in an uploaded file or
by a `-D` flag) counts at the use site and is listed in the notes (`Includes 2 decision(s) expanded from project
macro CLAMP`). Decisions produced by a **system-header macro** (`assert`, `isdigit`, ...) are treated like library
calls: not counted, but listed (`Not counted: 2 decision(s) inside system-header macro assert`). Nested macros are
attributed to the outermost macro. Nothing is counted twice.

## Preprocessor

Only the active branch of the chosen configuration exists (see `BUILD_CONFIGURATION.md`). `#if/#ifdef/...` lines
are not decisions. Inactive code is neither counted nor reported as a function.

## Where this differs from other conventions (deliberately, documented)

| Case | This application | Other tool/graph |
|---|---|---|
| Macro body decisions | counted (expanded code) | Lizard: not counted |
| `#if/#ifdef/#elif` | not counted; one configuration | Lizard: +1 for `#if/#ifdef/#elif` |
| `&&` in `T&&` / `if constexpr` / `static_assert` | not counted | token readers count |
| `for(;;)`, `while(1)` | +1 | a pruned CFG gives +0 (no branch exists) |
| `do{}while(0)` | +0 | token readers: +1 |
| `if constexpr` | +1 (pattern) | an instantiation's CFG: +0 for the discarded branch |
| `return a && b;` (logical value, not in a condition) | 1 per operator | GCC's gimple CFG adds one more branch for the materialised value; Clang's source-level CFG agrees with this convention |

Imported Excel values follow the originating tool's convention and are never recalculated.
