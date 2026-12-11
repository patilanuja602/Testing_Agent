# Stage 2 — Result Model Schema (`models/analysis_result.py`)

## Availability Enum
`MetadataAvailability`: `"available"` | `"partial"` | `"unavailable"` | `"not_applicable"`

## Typed Structures
- **`SourceRangeInfo`**: `file`, `start_line`, `end_line`, `start_col`, `end_col`, `start_offset`, `end_offset` (0-based UTF-8 byte offsets, half-open `[start_offset, end_offset)`), `availability`, `reason`.
- **`ParameterInfo`**: `index`, `name`, `type_spelling`, `canonical_type`, `type_category`, `is_pointer`, `is_lvalue_reference`, `is_rvalue_reference`, `is_array`, `is_function_pointer`, `is_const`, `is_volatile`, `is_restrict`, `pointee_const`, `pointee_volatile`, `pointee_restrict`, `has_default_argument`, `default_argument`, `source_range`, `availability`, `reason`.
- **`ReturnTypeInfo`**: `type_spelling`, `canonical_type`, `type_category`, `is_pointer`, `is_lvalue_reference`, `is_rvalue_reference`, `is_const`, `is_volatile`, `is_restrict`, `pointee_const`, `pointee_volatile`, `pointee_restrict`, `availability`, `reason`.
- **`SourceMetadata`**: `file_sha256`, `declaration_range`, `body_range`, `source_body`, `has_body`, `is_macro_expanded`, `body_availability`, `body_reason`, `sha256_availability`, `sha256_reason`.
- **`ConfigFunctionMetadata`**: `configuration`, `usr`, `usr_availability`, `usr_reason`, `parameters_info`, `parameters_availability`, `parameters_reason`, `return_type_info`, `source_metadata`.

## Extensions on Existing Models (Backward-Compatible)
- **`FunctionResult`**: `usr`, `usr_availability` (default `NOT_APPLICABLE` for Excel rows), `usr_reason`, `parameters_info`, `parameters_availability`, `parameters_reason`, `return_type_info`, `source_metadata`, `configuration_metadata`.
- **`FileResult`**: `source_sha256`.
