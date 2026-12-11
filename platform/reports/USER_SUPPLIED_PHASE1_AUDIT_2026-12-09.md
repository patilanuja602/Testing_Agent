# Phase 1 Performance and Accuracy Audit — v0.4.2

**Date:** 2026-12-09  
**Target Platform:** `AI_Testing_Platform_Integrated_v0.4.2` (Phase 1 v5.3.0 frozen + `integration/analyze.py`)  
**Benchmark Upstream:** `$HOME/industrial_cpp_benchmark/upstream/libmodbus` (`libmodbus 3.1.11`, untouched)  
**Scope:** Investigation, profiling, accuracy verification, and evidence-backed optimization proposals. **No frozen Phase 1, Phase 2, RAG, or Qwen files were modified.**

---

## 1. Benchmark Inputs Established (Task 1)

A disposable working copy of `$HOME/industrial_cpp_benchmark/upstream/libmodbus` was created in `/tmp/libmodbus_bench` and configured via `./autogen.sh && ./configure --disable-tests` on `x86_64-pc-linux-gnu` (`gcc 11.4.0`), generating `config.h` (9,345 B) and `src/modbus-version.h` (2,205 B). Developer-written tests (`tests/`) were excluded.

Two exact inputs were benchmarked using `.venv/bin/python` (Python `3.10.12`, `libclang==18.1.1`):

1. **Unconfigured Single File (`modbus.c`)**: `src/modbus.c` (`66,699` B, SHA-256 `839a86e4e5b7ea4e8b67b50d2165a71fed662a9b9bca2177bb907086a7653020`), without `config.h`, headers, or `compile_commands.json` — reproducing the reported `~61.877 s` / 56-record / 12-unavailable-CCN case.
2. **Configured Industrial ZIP (`/tmp/libmodbus_configured.zip`)**: `41 KB` ZIP (`14` entries, `12` source/header files + `config.h` + authentic `compile_commands.json` extracted from `make V=1` flags: `-DHAVE_CONFIG_H -I. -I.. -include ../config.h -DSYSCONFDIR="/usr/local/etc" -DLIBEXECDIR="/usr/local/libexec" -I../src -O2 -fPIC -DPIC`).

---

## 2. Performance Baselines & Memory Pressure (Task 2)

### 2.1 Standalone Phase 1 vs. Integrated v0.4.2

| Run | Mode / Input | `stage_uploads` | `source_snapshot` | `phase1_analysis` | `json_export` | `optional_reports` | Total Wall | Max RSS | Result |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| **A1** | Standalone `modbus.c` (Cold + `cProfile`) | 0.003 s | — | 53.322 s | 3.549 s | — | 56.873 s | — | 56 funcs (44 known, 12 unavail) |
| **A2** | Standalone `modbus.c` (Warm) | 0.002 s | — | 28.338 s | 3.382 s | — | 31.722 s | — | 56 funcs (44 known, 12 unavail) |
| **A3** | Standalone `libmodbus_configured.zip` (Cold + `cProfile`) | 0.462 s | — | 22.800 s | 2.020 s | — | 25.283 s | — | 121 funcs (121 known, 0 unavail) |
| **A4** | Standalone `libmodbus_configured.zip` (Warm) | 0.478 s | — | 13.368 s | 2.395 s | — | 16.242 s | — | 121 funcs (121 known, 0 unavail) |
| **B1** | Integrated `cli.sh analyze --fast-display` (`modbus.c`) | 0.002 s | 0.004 s | 32.718 s | 4.002 s | 0.000 s | 39.60 s | 254,448 KB | 56 funcs (44 known, 12 unavail) |
| **B2** | Integrated `cli.sh analyze --fast-display` (`configured.zip`, Cold, Qwen ON) | 0.524 s | 0.026 s | 14.186 s | 2.090 s | 0.000 s | 19.61 s | 211,588 KB | 121 funcs (121 known, 0 unavail) |
| **B3** | Integrated `cli.sh analyze --fast-display` (`configured.zip`, Warm, Qwen ON) | 0.510 s | 0.021 s | 14.170 s | 2.015 s | 0.000 s | 19.44 s | 212,168 KB | 121 funcs (121 known, 0 unavail) |
| **B4** | Integrated `cli.sh analyze` **Full** (`configured.zip`, Qwen ON) | 0.447 s | 0.022 s | 13.667 s | 2.069 s | **17.909 s** | 36.93 s | 212,032 KB | 121 funcs (121 known, 0 unavail) |
| **B5** | Integrated `cli.sh analyze --fast-display` (`configured.zip`, Warm, **Qwen OFF**) | 0.496 s | 0.022 s | 12.288 s | 1.907 s | 0.000 s | 17.69 s | 212,068 KB | 121 funcs (121 known, 0 unavail) |

> **Subprocess & import overhead:** In B1–B5, `adapter_before_manifest` minus measured stages is `~2.05 s` (Python + `libclang` initialization) plus `~0.8 s` subprocess startup.  
> **Optional Excel/CSV overhead:** Fixed in UI by `--fast-display` in v0.4.2, saving `17.909 s` (`B4` vs `B3`).

### 2.2 RAM & Swap Impact (`llama-server` Running vs. Stopped)

- **`llama-server` Running** (`qwen2.5-coder-7b-instruct-q4_k_m.gguf`, `--ctx-size 4096 --threads 8`):
  - `Mem`: `15 GiB` total, `9.0 GiB` used, `5.2 GiB` available
  - `Swap`: `2.0 GiB` total, `2.0 GiB` used (`3.0 MiB` free)
- **`llama-server` Stopped**:
  - `Mem`: `15 GiB` total, `5.6 GiB` used, `9.0 GiB` available
  - `Swap`: `2.0 GiB` total, `1.9 GiB` used (`151 MiB` free)
- **Impact:** Stopping `llama-server` frees `~3.4 GiB` RAM and reduces `phase1_analysis` from `14.170 s` to `12.288 s` (`1.882 s` / `13.3%` faster), confirming memory pressure is a secondary factor, **not** the primary bottleneck.

### 2.3 Per-Translation-Unit `libclang` Parse vs. Python `parse_unit`

Measured directly on the 4 configured `libmodbus` C files:

| File | Functions | Diagnostics | C `libclang` `Index.parse()` | Full `clang_backend.parse_unit()` | Python Overhead Share |
|---|---:|---:|---:|---:|---:|
| `src/modbus.c` | 55 | 0 | **0.158 s** | **4.906 s** | **96.8%** |
| `src/modbus-data.c` | 13 | 0 | **0.094 s** | **1.814 s** | **94.8%** |
| `src/modbus-rtu.c` | 27 | 0 | **0.118 s** | **2.922 s** | **96.0%** |
| `src/modbus-tcp.c` | 26 | 0 | **0.142 s** | **2.994 s** | **95.3%** |
| **Total (4 TUs)** | **121** | **0** | **0.512 s** | **12.636 s** | **95.9%** |

`libclang` itself parses all 4 C files in **0.512 seconds**. Nearly **96%** of `phase1_analysis` time is Python-side traversal, uncached path resolution, token slicing, and eager semantic metadata extraction.

---

## 3. Confirmed Root Causes (`cProfile` + Code Inspection) (Task 3)

### Root Cause 1: 10× Repeated Parsing on Unconfigured Single Files (`engine.py`)
- In `Phase1/core/complexity/engine.py:359-373`: when `basis == bc.UNKNOWN` and `self._build.explore_configurations` is `True`, `candidate_macros()` (`engine.py:104-127`) extracts the first `max_macros` (`3`) `#if`/`#ifdef` identifiers from `modbus.c` — **`_MSC_VER`, `_WIN32`, `HAVE_STRLCPY`** — and runs **4 extra `_parse()` calls** (`-D_MSC_VER=1`, `-D_WIN32=1`, `-DHAVE_STRLCPY=1`, and `all of ...`) on top of the base parse (**5 `_parse()` calls total**).
- Inside each `_parse()` (`engine.py:228-257`), missing headers (`config.h`, `modbus-private.h`) trigger empty-stub creation (`_make_stubs`) and a **second** `cb.parse_unit()` call (`-idirafter<stub_dir>`).
- **Result:** `5 × 2 = 10` full `parse_unit()` invocations (`51.508 s` in `A1` `cProfile`) for one `66.7 KB` file, yielding 56 configuration-merged function records instead of 55.
- When `compile_commands.json` is provided (`A3`), `basis == BUILD_DB`, so `parse_unit()` runs **4 times total** (once per TU) with **0** stub retries and **0** Windows/MSVC explorations.

### Root Cause 2: Eager Full-Project Semantic Metadata Collection During Phase 1 (`clang_backend.py`, `metadata_collector.py`, `semantic_collector.py`)
- `clang_backend.parse_unit()` unconditionally runs `metadata_collector.enrich_unit_metadata()` (`metadata_collector.py:496`) and `semantic_collector.collect_branches_and_calls()` (`semantic_collector.py:243`) for **every** function in **every** parse pass — including all 10 passes of `modbus.c` (`546` function visits) and all `121` functions of `libmodbus` even when the user only needs the Phase 1 complexity table first.
- In `A3` (`libmodbus_configured.zip`, 4 TUs, `22.370 s` profiled):
  - `metadata_collector.enrich_unit_metadata`: `8.377 s` (`37.4%` of analysis), of which `semantic_collector.collect_branches_and_calls` is `5.370 s` (`14,640` recursive `walk()` calls).
  - `clang_backend.run()`: `12.059 s` (`53.9%` of analysis), dominated by `_initializer_children` / `slice()` / `tokens()` (`3.463 s` across `10,948` slices, `194,027` `cindex.py:_get_instantiation` calls).

### Root Cause 3: Uncached `os.path.realpath()` in `clang_backend.py`
- `clang_backend.py:235-236` defines:
  ```python
  def _real(path: Optional[str]) -> str:
      return os.path.realpath(path) if path else ""
  ```
  Unlike `semantic_collector.py:117-122` (which uses `_REAL_CACHE`), `clang_backend._real()` has **no cache**.
- In `A3` (4 TUs), `posixpath.realpath` was called **`26,137` times** (`4.487 s` = `20.1%` of total analysis time, `116,083` `posix.lstat` syscalls). In `A1` (`modbus.c`), it was called **`35,457` times** (`6.843 s`).

### Root Cause 4: Full-TU `get_children()` Macro & Header Scans
- Both `clang_backend.run()` (`clang_backend.py:423`) and `enrich_unit_metadata()` (`metadata_collector.py:516`) iterate **every top-level cursor** in `tu.cursor.get_children()` — including all system headers (`stdio.h`, `sys/socket.h`, etc.) — calling `_real(f.name)` on every `MACRO_INSTANTIATION` and `MACRO_DEFINITION`.

---

## 4. Function-Level Accuracy & Diagnostic Verification (Task 4)

Comparison between **B1** (unconfigured single `modbus.c`: `56` records, `44` known CCN, `12` unavailable CCN, all `Warning`) and **B2** (configured `libmodbus_configured.zip`: `121` records, `121` known CCN, `0` unavailable CCN):

| Function | Lines | Provisional Token Count (Prompt) | Unconfigured `modbus.c` (B1) | Configured `libmodbus` (B2) | Exact Diagnostic / Status |
|---|---:|---:|---:|---:|---|
| `modbus_reply` | 782–1193 | 76 | `None` (`Warning`) | **76** (`Successful`) | B1: fatal `'modbus-private.h' file not found` (line 782); `34` decision tokens (first: `case` at line 811) unmatched in recovered AST. B2: 0 warnings. |
| `_modbus_receive_msg` | 358–527 | 43 | `None` (`Warning`) | **30** (`Warning`) | B1: fatal `'modbus-private.h' file not found` (line 358); `3` decision tokens (`&&` at line 462) unmatched. B2: **30** is the true Linux AST CCN (the token counter's 43 included inactive `#ifdef _WIN32` branches; B2 notes `depends on macro(s) _WIN32 that are undefined`). |
| `check_confirmation` | 558–715 | 38 | `None` (`Warning`) | **38** (`Successful`) | B1: fatal `'modbus-private.h' file not found` (line 558); `12` decision tokens (`case` at line 627) unmatched. B2: 0 warnings. |
| `send_msg` | 165–221 | — | `None` (`Warning`) | **12** (`Warning`) | B1: fatal `'modbus-private.h' file not found` (line 165); `1` decision token (`&&` at line 213) unmatched. B2: **12** (`depends on macro(s) _WIN32 that are undefined`). |
| `modbus_mapping_new_start_address` | 1985–2066 | — | **10** (`Warning`) | **10** (`Successful`) | B1 kept `10` with `Warning` (all decision tokens matched despite missing header). B2: `10`, `Successful`. |
| `modbus_write_bits` | 1480–1540 | — | `None` (`Warning`) | **11** (`Successful`) | B1: fatal `'modbus-private.h' file not found` (line 1480); `1` decision token (`if` at line 1518) unmatched. B2: 0 warnings. |

### All 12 Unavailable CCN Functions in Unconfigured `modbus.c` (B1)

Every single unavailable CCN (`None`) in B1 was **correctly withheld** by Phase 1's reliability gate (`clang_backend.py`) for the exact same root cause — missing `modbus-private.h` (causing Clang to emit `'modbus-private.h' file not found` and suppress further diagnostics/recovery) plus missing `config.h`:

1. `modbus_strerror` (lines 44–80) — 15 unmatched decision tokens (first: `case` at line 47)
2. `compute_response_length_from_request` (lines 129–162) — 8 unmatched decision tokens (first: `case` at line 135)
3. `send_msg` (lines 165–221) — 1 unmatched decision token (`&&` at line 213)
4. `modbus_send_raw_request_tid` (lines 223–259) — 1 unmatched decision token (`||` at line 237)
5. `compute_meta_length_after_function` (lines 273–309) — 6 unmatched decision tokens (first: `||` at line 280)
6. `compute_data_length_after_meta` (lines 312–344) — 5 unmatched decision tokens (first: `case` at line 320)
7. `_modbus_receive_msg` (lines 358–527) — 3 unmatched decision tokens (first: `&&` at line 462)
8. `check_confirmation` (lines 558–715) — 12 unmatched decision tokens (first: `case` at line 627)
9. `modbus_reply` (lines 782–1193) — 34 unmatched decision tokens (first: `case` at line 811)
10. `read_io_status` (lines 1229–1269) — 1 unmatched decision token (`?` at line 1262)
11. `modbus_write_bit` (lines 1458–1466) — 1 unmatched decision token (`?` at line 1465)
12. `modbus_write_bits` (lines 1480–1540) — 1 unmatched decision token (`if` at line 1518)

When `config.h`, `src/*.h`, and `compile_commands.json` are present (**B2**), **all 121 functions across all 4 C files resolve with 0 unavailable CCNs and 0 compiler errors**. Notice also that `_modbus_receive_msg` demonstrates why a token-only counter must **not** replace Clang: the token counter over-counted `43` by including `#ifdef _WIN32` branches, whereas Clang accurately measured `30` for the Linux target.

---

## 5. Evidence-Supported Optimization Recommendations (Task 5)

1. **Cache `_real()` in `Phase1/core/complexity/clang_backend.py:235` (Zero behavioural change, ~20–25% speedup immediately):**
   Add a bounded dict cache (matching `semantic_collector.py:117-122`) to `clang_backend._real()`. Eliminates `26,000–35,000` redundant `os.path.realpath()` / `lstat` calls (`4.5–6.8 s` saved per run).
2. **Collect `semantic_collector` / `metadata_collector` lazily or on-demand for selected functions (`Phase 1` vs `Phase 2` handoff):**
   - For the **Analyze** UI step (which only needs CCN, line ranges, file status, and signatures to populate the selection table), skipping or deferring `enrich_unit_metadata()` (`8.38 s` in `A3`, `21.07 s` in `A1`) cuts `phase1_analysis` by **~40%**, and only computing full semantic metadata for the **user-selected functions** before Phase 2 generation preserves 100% of Phase 2's required metadata and byte-span integrity checks.
   - Note: `Phase1` is currently frozen by `PHASE1_FROZEN_SHA256.txt`; any Phase 1 edit requires explicit owner authorization and re-freezing the Phase 1 manifest.
3. **Avoid Windows/MSVC/unknown macro exploration when an authentic Linux build config or user-selected target is present (`engine.py` / `build_config.py`):**
   - Always supply `compile_commands.json` (or explicit `-DHAVE_CONFIG_H -I...` flags) in the UI/CLI so `basis != UNKNOWN`, reducing `modbus.c` parses from **10** down to **1** (`~51.5 s` -> `~4.9 s`).
   - Where `basis == UNKNOWN` is used for exploratory analysis, skip `enrich_unit_metadata()` on exploratory `-D` variants (`engine.py:368`) and/or filter obvious foreign-OS macros (`_WIN32`, `_MSC_VER`) when running on a Linux host unless requested.
4. **Reuse `clang_backend.run()` macro maps instead of re-scanning `tu.cursor.get_children()` in `enrich_unit_metadata()` (`metadata_collector.py:516`):**
   Eliminates a second full-TU cursor walk across all system headers per translation unit.
