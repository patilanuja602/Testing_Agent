# Embedded compilers (Green Hills / GHS and others): what is supported, what is not, what is still needed

## Bottom line
**GHS compatibility is NOT established.** No Green Hills compiler, manual, project, build log or source file was available when this
was assessed, so nothing below is a claim about GHS behaviour; it is a statement of what this application does with *any* foreign
embedded toolchain, verified with tests that use illustrative GHS-style input. Until the items in "Information still required" are
supplied and tested, results for GHS-built code must be treated as **not build-specific**, and the application says so itself.

## The analysis context is always "Clang 18 on x86-64 Linux"
Whatever flags are supplied, the code is preprocessed and parsed by Clang for the **host** target. Consequences (all demonstrated, see tests):

| Aspect | What happens | Evidence |
|---|---|---|
| Predefined macros (`__arm__`, `__ghs__`, `__GNUC__` value, endianness, `__SIZEOF_*`) | Those of Clang/x86-64. A branch that tests `__arm__` is **not** taken | `--target=arm-none-eabi` turned a CCN of 2 into 3 on the same source (`test_a_target_chosen_by_the_user_...`); without it the app reports the tested-but-undefined macro |
| Type sizes / ABI (`sizeof(long)`, alignment, enum size) | Host's. Only matters where preprocessor or constant conditions depend on them | not separately tested; flagged as limitation |
| Vendor keywords / extensions | Not understood unless Clang accepts them; otherwise errors | `__interrupt`, `__packed` (illustrative) without definition -> value withheld or warned; `-D__interrupt=` fixes it (`test_ghs_style_vendor_keywords_...`) |
| `#pragma ghs ...` (any unknown pragma) | Ignored by Clang (no effect on control flow) | same test |
| Inline assembly dialect | GNU-style `__asm` parses; a compiler-specific assembly *function body* syntax would be a parse error -> withheld | not tested with real GHS asm |
| Include directories | Applied from `-I`/`-isystem`/`-iquote`/`-include` (mapped into the upload); the compiler's own system include directories (e.g. a GHS `libc`) are **not** available | `test_compile_commands_json_...` |

## What the application does with compiler arguments

| Argument kind | Treatment | Safe? |
|---|---|---|
| `-D NAME[=v]`, `-U NAME` | applied | yes: this is exactly what the preprocessor needs |
| `-I`, `-isystem`, `-iquote`, `-idirafter` | applied; paths below the original build root remapped into the upload; paths outside the upload ignored **and listed** | yes, if the headers are uploaded |
| `-include FILE`, `-imacros FILE` | applied (remapped) | yes: the supported way to inject the compiler's predefined macros (see below) |
| `-std=...`, `-f[no-]exceptions/rtti`, `-funsigned-char` ... (GCC/Clang spelling) | applied | only if the original compiler means the same; otherwise the user must check |
| `--target=`, `-march=`, `-mcpu=`, `-mthumb`, `-mfloat-abi=` ... | **compile_commands.json: never applied** (their meaning belongs to the original compiler) and a toolchain warning is raised. **Flag box: applied only because the user typed it** and labelled "Clang's model of that target, not your compiler's" | no equivalence to a GHS target is claimed |
| Compiler-specific options (`-cpu=...`, `-bsp ...`, `--c99`, `-object_dir=...`, or anything unknown) | **ignored and listed per file** (cosmetic ones such as `-O2 -g -Wall` only in the project notes) | n/a |
| The compiler executable itself | read from the compile database entry: anything that is not host `gcc/g++/cc/c++/clang/clang++` marks the file **"Toolchain/target NOT reproduced"** | n/a |

(The GHS option spellings used by the *warning heuristic* (`-cpu`, `-bsp`) come from general knowledge, are unverified, and are
only used to raise a warning. Any compiler other than host gcc/clang triggers the same warning without them.)

## What the user sees when information is missing (all tested in `tests/test_strictness.py`)
* **Foreign compiler or target flags** -> file status *Warning*, every function row *Analysis Warning*, build basis says "analysed with Clang on the host target", untranslated flags listed.
* **Macro tested by `#if/#ifdef` but defined nowhere in the analysed context** (including compiler macros like `__arm__`, `__ghs__`) -> file warning naming the macros, and a warning on every function whose active code depends on them. Defining (`-D`) or explicitly undefining (`-U`) the macro removes the warning: that is a decision, not missing information.
* **Missing header** -> replaced by an empty stub only so that parsing can continue; the file lists the missing headers, **every function of the translation unit is marked unverified**, and a function that uses an undeclared name (which might be a macro from that header) has its **value withheld** with the syntax-tree lower bound in the message.
* **Unknown build** -> never described as build-specific; default configuration plus labelled explored alternatives.
* **Compiler errors outside function bodies** -> file warning.
* **Clang error recovery** -> decisions that cannot be matched to the tree withhold the value (see `ARCHITECTURE_DECISION.md`).

## Recommended procedure for GHS-built code (to be validated by you)
1. Produce a `compile_commands.json` from your build (or collect the real compile lines) with the project's `-D`, `-I`, `-include` options.
2. Use your compiler's *documented* option to print its predefined macros, save the result as a header (`ghs_predefs.h`), upload it, and add `-include ghs_predefs.h` (and `-D__interrupt=` style definitions for keywords Clang does not know) in the flag box. This makes the preprocessor see the same macro set; it does **not** change type sizes/ABI.
3. Inspect the warnings: every remaining warning is an essential difference between the analysis and your build.
4. Compare with your existing tool's report on the same module (`scripts/compare_with_report.py`) and classify every difference.

## Information still required before any GHS compatibility claim
* Your GHS compiler version(s), target family/families, language standards in use, and the exact compile command lines (or the build tool's compile log / project export).
* The compiler's predefined macro list for each target/configuration.
* Representative sources with the vendor extensions you really use (keywords, pragmas, asm, attributes, interrupt/section qualifiers).
* Reference complexity reports of your existing tool for the same sources and its counting rules.
* Decision whether Phase 1 must support the Windows/macOS hosts: only Linux x86-64 was tested; compiler builtin-header discovery is Linux-specific (`UTP_CLANG_ISYSTEM` overrides it).

## Other compilers (IAR, Keil/ARMCC, TI, GCC cross compilers)
Same treatment as above; **none tested**. GCC cross compilers are recognised as foreign (`arm-none-eabi-gcc`). GCC-style extensions that Clang also supports (`__attribute__`, GNU `__asm`, statement expressions, `typeof`) parse; others do not.
