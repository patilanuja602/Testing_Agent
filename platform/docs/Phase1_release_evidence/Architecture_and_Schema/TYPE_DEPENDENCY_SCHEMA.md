# Stage 4 — Type Dependency Schema (`models/analysis_result.py`)

- **`TypeReferenceInfo`**: `context_kind` (`"return_type"`, `"parameter"`, `"local_var"`, `"member"`, `"expression"`, `"allocation"`), `source_range` (`SourceRangeInfo`).
- **`TypeDependency`**:
  - `dependency_id` (`"type-0001"`, ...), `function_id`, `configuration`
  - `type_spelling`, `canonical_type`, `type_category` (`builtin`, `pointer`, `lvalue_reference`, `rvalue_reference`, `array`, `function_pointer`, `typedef`, `record`, `enum`, `union`, `template_type`, `incomplete`, `void`, ...)
  - `decl_name`, `decl_usr`, `declaration_range`
  - `is_typedef`, `underlying_type` (preserves typedef chain, e.g. `MyInt2` -> `MyInt` -> `int`)
  - `pointer_depth`, `reference_kind` (`"lvalue"` | `"rvalue"` | `None`), `is_const`, `is_volatile`, `is_restrict`, `is_array`, `array_size`
  - `template_arguments`, `base_classes`, `is_incomplete`
  - `references`, `ownership`, `resolution_status`, `availability`, `reason`
