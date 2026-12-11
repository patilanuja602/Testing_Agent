# Phase 1 v5.3.0 — Structured Metadata Schema Overview

All structured metadata is defined in `models/analysis_result.py` and populated by `core/complexity/clang_backend.py`, `core/complexity/semantic_collector.py`, and `core/complexity/metadata_collector.py`.

## Core Model Hierarchy

- **`AnalysisRun`**: Project-level run metadata (`project_name`, `created_at`, `origin`, `engine`, `engine_version`, `configurations`, `file_results`, `skipped_files`, `warnings`, `functions`).
- **`FunctionResult`**:
  - **Identity & CCN**: `file`, `function`, `long_name`, `signature`, `language`, `kind`, `engine`, `origin`, `configuration`, `function_id`, `ccn`, `threshold_status`, `analysis_status`, `start_line`, `end_line`, `nloc`, `parameters`, `token_count`.
  - **Stage 2 Identity & Provenance**:
    - `usr`, `usr_availability`, `usr_reason`
    - `parameters_info: List[ParameterInfo]` (`index`, `name`, `type_spelling`, `canonical_type`, `type_category`, pointer/ref/array/fn_ptr/qualifier flags, `has_default_argument`, `default_argument`, `source_range`)
    - `return_type_info: Optional[ReturnTypeInfo]`
    - `source_metadata: Optional[SourceMetadata]` (`file_sha256`, `declaration_range`, `body_range`, `source_body`, `has_body`, `is_macro_expanded`, availability/reason fields)
    - `configuration_metadata: Dict[str, ConfigFunctionMetadata]` (preserves per-configuration snapshots when identical CCN rows are merged)
  - **Stage 3/3B Branch & Call Metadata**:
    - `branch_facts: List[BranchConditionFact]` (`fact_id`, `construct_kind`, `condition`, `source_range`, `body_range`, `parent_fact_id`, `child_fact_ids`, `origin`, `macro_provenance`, `case_range`, `ccn_status`, `is_compile_time`, `counts_as_ccn_decision`, `excluded_from_ccn`, `exclusion_reason`)
    - `call_dependencies: List[FunctionCallDependency]` (`call_id`, `call_expr_kind`, `operation_kind`, `dispatch_kind`, `call_resolution_status`, `target_scope`, `definition_presence`, `target: CallTargetInfo`, `allocation_info`, `argument_count`, `source_range`)
  - **Stage 4 Variable & Type Dependencies**:
    - `variable_dependencies: List[VariableDependency]` (`dependency_id`, `declaration: VariableDeclarationInfo`, `references: List[VariableReferenceInfo]`)
    - `type_dependencies: List[TypeDependency]` (`dependency_id`, `type_spelling`, `canonical_type`, `type_category`, `is_typedef`, `underlying_type`, `pointer_depth`, `reference_kind`, `array_size`, `template_arguments`, `base_classes`, `is_incomplete`, `ownership`, `references`)

See `JSON_SCHEMA.md`, `VARIABLE_DEPENDENCY_SCHEMA.md`, and `TYPE_DEPENDENCY_SCHEMA.md` in this folder for full field-level details.
