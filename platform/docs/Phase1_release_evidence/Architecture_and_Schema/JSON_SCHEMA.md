# Stage 5 — Canonical JSON Export Schema (`1.0.0`)

## Top-Level Structure

Produced by `services.report_generator.build_json_dict(run, cfg)` and serialized as UTF-8 JSON by `build_json(run, cfg)`:

- `schema_version`: `"1.0.0"`
- `project_name`: string
- `created_at`: ISO-8601 UTC timestamp string
- `origin`: `"source"` | `"excel"`
- `engine`: string
- `engine_version`: string
- `threshold`:
  - `value`: integer
  - `rule`: string
- `configurations`: sorted list of strings
- `summary`:
  - `functions_total`: integer
  - `within_threshold`: integer
  - `exceeds_threshold`: integer
  - `not_analyzed`: integer
  - `warning`: integer
  - `average_complexity`: float or null
- `files`: list of serialized `FileResult` objects (`path`, `language`, `status`, `functions_found`, `warnings`, `error`, `configuration`, etc.)
- `skipped_files`: list of serialized `SkippedFile` objects
- `warnings`: list of run-level warning strings
- `functions`: list of serialized `FunctionResult` objects, each containing:
  - Identity & CCN: `file`, `function`, `long_name`, `signature`, `language`, `kind`, `engine`, `origin`, `configuration`, `function_id`, `ccn`, `threshold_status`, `analysis_status`, `start_line`, `end_line`, `nloc`, `parameters`, `token_count`, `imported_threshold`, `warnings`, `notes`, `original_data`
  - Stage 2: `usr`, `usr_availability`, `usr_reason`, `parameters_info`, `parameters_availability`, `parameters_reason`, `return_type_info`, `source_metadata` (including full untruncated `source_body` and `file_sha256`), `configuration_metadata`
  - Stage 3: `branch_facts`, `branch_facts_availability`, `branch_facts_reason`, `call_dependencies`, `call_dependencies_availability`, `call_dependencies_reason`
  - Stage 4: `variable_dependencies`, `variable_dependencies_availability`, `variable_dependencies_reason`, `type_dependencies`, `type_dependencies_availability`, `type_dependencies_reason`

## Guarantees

- **Deterministic**: Uses `sort_keys=True` and deterministic dataclass/enum serialization (`_serialize_value`).
- **No `repr` fallback**: All dataclasses, Enums, Paths, and datetimes are converted cleanly to JSON-native types.
- **No silent truncation**: Full source bodies and nested dependency arrays are preserved intact.
- **No Clang re-run**: Reads strictly from the in-memory `AnalysisRun`.
