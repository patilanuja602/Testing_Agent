# Stage 3 — Branch & Condition Schema (`models/analysis_result.py`)

- **`ConditionSourceInfo`**: `text`, `source_range` (`SourceRangeInfo`), `is_macro_expanded`, `availability` (`MetadataAvailability`), `reason`.
- **`BranchConditionFact`**:
  - `fact_id` (`"br-0001"`, ...)
  - `function_id` (enclosing `FunctionResult.function_id`)
  - `construct_kind` (`"if"`, `"else_if"`, `"else"`, `"if_constexpr"`, `"for"`, `"range_for"`, `"while"`, `"do_while"`, `"switch"`, `"case"`, `"default"`, `"catch"`, `"ternary"`, `"logical_and"`, `"logical_or"`)
  - `condition` (`ConditionSourceInfo`)
  - `source_range` (`SourceRangeInfo` — construct span)
  - `body_range` (`SourceRangeInfo` — branch/loop/case body span)
  - `parent_fact_id` / `child_fact_ids`
  - `associated_info` (`"has_else"`, `"else_of:..."`, `"case_label:..."`, `"alternative_token:and"`, `"alternative_token:or"`)
  - `configuration` (active build configuration label)
  - `is_compile_time`, `counts_as_ccn_decision`, `excluded_from_ccn`, `exclusion_reason`
  - `availability`, `reason`
