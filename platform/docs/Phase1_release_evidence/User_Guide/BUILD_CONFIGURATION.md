# Build configuration

Complexity depends on the build: macros, `#if/#ifdef`, include paths and the language standard decide which code the
compiler sees. The application therefore analyses **one concrete configuration at a time** and always states how that
configuration was obtained (column *Build basis* in the file table, sheet *File Status*, `Configuration` per function).

| Basis | Source | What the application claims |
|---|---|---|
| **compile_commands.json** | uploaded with the project (ZIP member or separate file) | the flags of *that file's* entry were applied **with Clang on the host target**. This is not "the real build": the original compiler's predefined macros, keywords, type sizes and ABI are not reproduced (see `EMBEDDED_COMPILERS.md`); a foreign compiler or target flag in the entry adds an explicit *Toolchain/target NOT reproduced* warning |
| **User flags** | text box *Compiler flags* (`-DNAME=1 -Iinclude -std=c++17`) | one configuration written by the user, analysed with Clang. `--target=`/`-m*` are accepted here only because the user typed them and are labelled as Clang's model of that target |
| **Unknown** | nothing supplied (or only flags that are ignored) | default configuration (no `-D`); **never presented as the real build** |

No basis is ever described as "exact". A file is *Successful* only when nothing essential is missing for it (see "Missing information" below).

## compile_commands.json

### Data model (Clang JSON Compilation Database)
The specification allows **several command objects for the same source file** (one per build configuration). All of them are kept:

* **Entry** = one command object (original `directory`, full `arguments`/`command`, `output`, parser-relevant flags, compiler, position in the file),
  with a stable `ent-xxxxxxxx` id. Only *exact* duplicates (same file, directory, arguments and output) are merged - on purpose, with their count and
  JSON positions recorded and reported in the project notes.
* **Configuration** = the entries whose parser-relevant flags are the same once paths are normalised. It has a stable id `cfg-xxxxxxxx` derived from the
  original, normalised flags (not from temporary upload paths), so the id is the same between runs. Commands that differ in macros, include paths, `-std=`
  or in target/CPU options (which are not applied, but distinguish) are **different configurations and are never merged**. Commands that differ only
  in `output`/`directory`/cosmetic flags share one configuration (one analysis) and keep their metadata.
* A file with one configuration is labelled `build database` (unchanged). A file with several is labelled `build database cfg-xxxxxxxx [-DPLATFORM_A ...]`
  and every function row/Function ID names its configuration.

### Which configuration is used
* **Default: all configurations of the file are analysed separately** and the file gets a warning saying that none of them represents the file on its own.
  Rows with identical results are merged and list every configuration they hold for; rows that differ are separate and marked *Configuration-dependent*.
* **Selection:** in the UI (*Build configuration* -> *Compilation configurations*) the tester can pick one configuration per such file; the result is
  labelled *SELECTED by the user*. Programmatically: `BuildSettings.config_selection = {display path: cfg id or unique prefix}`.
* An unknown or ambiguous selection (no such id, or a prefix that matches several) **never picks one**: a warning says so and all are analysed.

### Matching a command to an uploaded file (deterministic; never guesses)
1. The source path is normalised: forward slashes, `.`/`..` resolved, Windows drive letters recognised (case-insensitive), relative paths resolved against the
   command's `directory`. A relative path with no usable `directory` is **never** resolved against the application's working directory.
2. Commands whose whole uploaded path is a trailing part of the original path and match exactly one uploaded file vote for the mapping *original build root ->
   uploaded root*; the dominant mapping is then applied **exactly** to every command below that root (so several modules that each contain `src/main.c` resolve correctly).
3. Otherwise the longest common trailing path decides, but only if **exactly one** uploaded file has it and it is more than a bare file name.
4. **Ties are ambiguous:** the command is listed (project notes, file warnings and a UI warning name the candidates) and **no flags are applied to any of them**.
   A command matching only a file name, or no file, is listed as unmatched with the reason.
5. **The tester can resolve an ambiguous command** (UI: *Build configuration* -> *Command for <source> applies to*; API:
   `BuildSettings.command_assignments = {source as written in the database: display path of one candidate}`). Only then is it applied, to exactly that file, and the
   project notes say it was *ASSIGNED by the user*. An assignment to a file that is not a candidate is ignored and reported. This is the way to resolve e.g. several uploaded
   archives with the same layout (their display paths are prefixed with the archive name: `one/src/main.c`, `two/src/main.c`).

### Paths in flags (`-I`, `-isystem`, `-iquote`, `-idirafter`, `-include`, `-imacros`)
* resolved as above (relative to the command's `directory`); a path below the original build root maps to the same place in the upload, must exist there and must not
  resolve (through a link) to a place outside the upload;
* a path **outside the upload** is used only if it is a recognised system include location of this machine (`/usr/include`, `/usr/lib/gcc`, `/usr/lib/clang`,
  `/usr/lib/llvm-*`, ...) or listed in `UTP_ALLOWED_INCLUDE_ROOTS` (`os.pathsep`-separated). **Any other directory is never read implicitly - even if it happens to
  exist on the analysis machine** - and the flag is reported per file with the reason (`... (not used)`), so the missing-header handling below applies.
* other flags: `-D -U -std= -f...` applied; cosmetic flags in the project notes; semantic ignored flags (`-m*`, `--target`, unknown) per file as warnings.
* Nothing is executed; only the first compile_commands.json of an upload is used; response files (`@flags.txt`) are not read.

## Unknown build: explored alternatives

When nothing is known and a file (or a project header it includes) contains conditional compilation, the application
does **not** merge branches. It parses the default configuration plus alternatives and reports them separately:

1. the names tested by `#if/#ifdef/#ifndef/#elif` (excluding include guards, names defined in the project and
   compiler-reserved `__names`) are collected; at most 6 (`BuildSettings.max_macros`);
2. one extra parse per name with `-DNAME=1`, plus one with all of them defined;
3. a function whose value is identical everywhere gets one row ("Same result in all N explored configurations");
   a function that differs gets **one row per distinct result**, each labelled with its configuration, a warning and a
   distinct *Function ID* (`...|cfg:-DMODE_FAST=1`).

The file status is *Warning* (never *Successful*) with the message that the result is not the real build. This
exploration is a **heuristic, not exhaustive**: values compared with `#if VERSION >= 3`, combinations of several
switches and mutually exclusive switches other than "all defined" are not enumerated. For a result you can rely on, supply
compile_commands.json or flags.

## Missing information (never reported as exact)
| Situation | Result |
|---|---|
| Header not found | replaced by an empty stub **only to let parsing continue**; the file lists it; every function of that translation unit gets a warning; a function using an undeclared name (possibly a macro from the header) has its **value withheld** with the lower bound in the message |
| Name used like a function/value/type but undeclared | value withheld (it may be a macro whose decisions are invisible); lower bound shown |
| Macro tested by `#if/#ifdef` but defined nowhere in the analysed context (sources, analysed headers, flags, Clang's predefined set) | file warning + warning on functions whose active code depends on it; `-D`/`-U` for it removes the warning |
| Compiler/target macros (`__arm__`, `__ghs__`, ...) not defined | same, worded as compiler/target macros |
| Foreign compiler / target flags | file *Warning*, every function *Analysis Warning* |
| Compiler errors inside a function | value withheld unless all decision tokens match the syntax tree **and** no undeclared name is involved |
| Compiler errors outside functions | file warning |
| Flags typed but all ignored | still "unknown build" |

## Includes

* Quoted/angle includes that do not resolve are looked up by path suffix in the upload and the matching directory
  is added as `-I` (several candidates: the nearest is used and a warning names the ambiguity).
* Includes that exist nowhere are replaced by an **empty stub** so parsing continues (a missing include is *fatal* for
  Clang and would silence all later diagnostics). Functions that need the missing declarations are reported with a
  warning or their value is withheld (see `KNOWN_LIMITATIONS.md`); the file warning lists the missing headers.
* System headers come from the machine (C library and C++ standard library headers, plus the compiler's builtin headers
  found under `/usr/lib/llvm-*/lib/clang/*/include` or `/usr/lib/gcc/*/*/include`; override with `UTP_CLANG_ISYSTEM`).

## Headers and language

A header is analysed in the language of the translation units that **really include it** (inactive `#if` branches
and comments are not evidence). A header included by both C and C++ sources is analysed in both and reported
once per language. A header included by nobody is parsed on its own (content decides C++ vs C; if undecidable it is
parsed as both and both results are reported when they differ). A header reached through several sources is reported once
when the results are identical, and once per distinct result otherwise.
