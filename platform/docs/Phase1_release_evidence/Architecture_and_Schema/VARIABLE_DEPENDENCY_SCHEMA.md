# Stage 4 — Variable Dependency Schema (`models/analysis_result.py`)

- **`VariableUsageKind`**: `declaration`, `read`, `write`, `read_write`, `address_taken`, `dereference`, `array_index`, `member_access`, `condition_use`, `call_argument`, `lambda_capture`, `unknown`.
- **`VariableScopeKind`**: `parameter`, `local`, `global`, `static_local`, `static_global`, `member`, `unknown`.
- **`VariableDeclarationInfo`**: `name`, `usr`, `decl_kind`, `type_spelling`, `canonical_type`, `scope`, `storage_class`, `is_array`, `is_pointer`, `is_reference`, `is_typedef`, `is_auto`, `ownership` (`CallTargetScope`), `declaration_range` (`SourceRangeInfo`).
- **`VariableReferenceInfo`**: `usage_kind`, `used_in_condition`, `source_range`, `is_macro_expanded`.
- **`VariableDependency`**: `dependency_id` (`"var-0001"`, ...), `function_id`, `declaration`, `references`, `configuration`, `resolution_status`, `availability`, `reason`.
