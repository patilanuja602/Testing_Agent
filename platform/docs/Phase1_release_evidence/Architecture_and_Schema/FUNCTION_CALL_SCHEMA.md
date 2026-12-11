# Stage 3 — Function Call Schema (`models/analysis_result.py`)

- **`CallResolutionKind`**: `"direct"` | `"virtual_dispatch_possible"` | `"indirect"` | `"unresolved"` | `"external"`
- **`CallTargetInfo`**:
  - `callee_name`, `qualified_name`, `callee_usr`, `referenced_kind`
  - `is_member_call`, `is_constructor_call`, `is_operator_call`, `is_virtual_dispatch_possible`, `is_external`, `is_lambda_call`
- **`FunctionCallDependency`**:
  - `call_id` (`"call-0001"`, ...)
  - `caller_function_id`
  - `call_expr_kind` (`"CALL_EXPR"`, `"CXX_NEW_EXPR"`, `"CXX_DELETE_EXPR"`)
  - `classification` (`CallResolutionKind`)
  - `target` (`CallTargetInfo`)
  - `argument_count`
  - `source_range` (`SourceRangeInfo`)
  - `configuration`
  - `resolution_status` (`MetadataAvailability`)
  - `reason`
  - `ownership_resolved`
