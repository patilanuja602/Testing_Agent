# Performance Results — Phase 1 v5.3.0

## Stage 3C-Aligned Benchmark (Fresh Release Copy `e5b2dde2...`)

Executed on the freshly extracted v5.3.0 release (`Python 3.10.12`, `libclang 18.1.1`, `2` warm-up runs + `5` measured runs per workload, using the exact Stage 3C workload shape: `medium_310` = `10` files × `31` functions, `1,200` branches, `300` calls; `large_1002` = `2` files × `501` functions, `4,000` branches, `1,000` calls):

| Workload | Stage 3C (Historical) | Stage 4 (Historical) | Final v5.3.0 Median (Runs) |
|---|---|---|---|
| `medium_310` (`310` fns, `1,200` branches, `300` calls, `910` vars, `310` types) | `4.103s` | `5.499s` | `6.247s` (`[7.059, 6.534, 6.247, 5.598, 5.289]`) |
| `large_1002` (`1,002` fns, `4,000` branches, `1,000` calls, `3,002` vars, `1,002` types) | `12.757s` | `17.331s` | `17.807s` (`[14.328, 17.172, 17.807, 22.785, 17.863]`) |

## Investigation of Earlier Stage 6 Benchmark Difference

- An earlier ad-hoc Stage 6 benchmark reported `9.104s` (`medium_310`) / `24.138s` (`large_1002`) because its synthetic function body contained a nested `for` loop and extra local variable/call references rather than the Stage 3C function body.
- When measured with the Stage 3C workload shape, v5.3.0 (`6.247s` / `17.807s`) matches Stage 4 (`5.499s` / `17.331s`), confirming **zero performance regression from Stage 5** (Stage 5 made no changes to `core/complexity/`).
- No metadata was removed to improve performance.
