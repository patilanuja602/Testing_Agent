# Known limitations (Phase 1 final)

Nothing here is hidden by the application: each case is either reported per file/function or listed in the notes.

1. **The number is only as good as the configuration.** Without `compile_commands.json` or flags the build is unknown;
   the default configuration (and a bounded exploration, see `BUILD_CONFIGURATION.md`) is analysed and labelled
   *not the real build*. The exploration is a heuristic, not exhaustive (value-based `#if`, combinations).
2. **Host target; GHS not established.** Analysis runs as Clang on x86-64 Linux. A foreign compiler's predefined macros, keywords,
   type sizes and ABI are not reproduced (macros can be supplied with `-include`/`-D`; sizes/ABI cannot). Foreign-toolchain files are
   labelled and every row carries a warning. **Compatibility with Green Hills (GHS) builds was not verified**: no GHS toolchain, manual or project
   was available (`EMBEDDED_COMPILERS.md` lists what is needed).
3. **Vendor extensions** (`__interrupt`, `__far`, `#pragma` dialects, IAR/Keil/ARMCC/TI keywords, inline-assembly syntax of
   those compilers) are not parsed by Clang unless defined away or supported by Clang. Only `__interrupt` defined empty via
   `-D__interrupt=` and GCC-style `__asm`/`__attribute__` were tested. Unsupported syntax makes the affected functions
   "withheld" or "warning", or hides functions (reported by the inventory cross-check). It is never counted silently.
4. **Missing headers/types/macros.** An undeclared name may be a macro, so such functions are **withheld** (lower bound given); every function
   of a translation unit with a missing header carries a warning; macros tested but undefined are reported. Providing include paths, the
   missing headers or flags resolves them. A function with a *type* error (no undeclared name) whose decisions all match keeps its value
   **with a warning**: semantic effects of the error (e.g. an operand type that really has an overloaded `&&`) cannot be excluded.
   The withholding is deliberately conservative: some correct values are withheld.
5. **Reconciliation is conservative and imperfect.** In a function with errors an unmatched `&&` (could be a rvalue
   reference) withholds the value; some valid values are therefore withheld. Tokens inside macro invocation arguments
   are assumed accounted for by the expansion. The inventory cross-check (token reader) only runs on files with errors and
   can miss functions.
6. **Macros.** Attribution is by the outermost macro. Decisions inside system-header macros (`assert`...) are excluded
   (notes list them), so `assert` strictness depends on that convention. A decision in a macro *argument* that the macro
   expands inside a system macro is attributed to that macro.
7. **Templates.** Pattern-level only; instantiation-specific control flow (`if constexpr` discarded branches, fold
   expansion) is not modelled. Dependent code whose meaning depends on instantiation (`&&` that becomes an overloaded
   operator for some `T`) is counted as the built-in operator.
8. **Language standards.** Default is gnu17 (C) / gnu++20 (C++); flags `-std=` override. Old dialects (K&R, implicit int,
   C89 declarations) may produce errors; C++23 syntax depends on libclang 18 support.
9. **compile_commands.json**: commands are matched by normalised path, an inferred root mapping and a unique trailing path (`BUILD_CONFIGURATION.md`). Ambiguous
   commands are NOT applied unless the tester assigns them to one candidate (UI picker); name-only matches are never applied (listed). Response files and include
   directories outside the upload (other than system locations or `UTP_ALLOWED_INCLUDE_ROOTS`) are not honoured and are reported. A file with several
   configurations is analysed under all of them by default: this multiplies analysis time by the number of configurations.
10. **Standalone headers** (no uploaded includer) are parsed alone and may lack macros/types of their includers (warning).
11. **Not supported**: Objective-C/C++, CUDA, Arduino `.ino`, Python (the vendored reader remains but is not enabled),
    SEH constructs (counted in code, untested here).
12. **Platforms.** Tested on Linux x86-64 only. Windows/macOS use other libclang wheels (not tested) and the compiler builtin-header discovery is Linux-specific (override: `UTP_CLANG_ISYSTEM`).
13. **Provenance of libclang.** The pip wheel's native library is built by a third-party packager from LLVM source (not an LLVM binary release); the same tests pass with Ubuntu's own libclang 18.1.3 via `UTP_LIBCLANG_FILE`. Security review item (see `LICENSES.md`).
14. **Performance**: sequential; header-heavy C++ TUs ~1 s each; configuration exploration multiplies parses of files with
    conditional compilation (<= 8 per source file). Not measured on very large industrial code bases.
15. **UI verification** uses Streamlit's `AppTest` (executes the real application script and serialises the shown tables with
    Arrow) but not a real browser.
