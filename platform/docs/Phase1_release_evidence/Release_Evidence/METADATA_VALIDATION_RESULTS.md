# Metadata Validation Results — Phase 1 v5.3.0

## Final Feature Inventory (Populated, Displayed, and Exported)

| Feature | Model & Collector | UI Inspector Tab | JSON (`1.0.0`) | Excel | CSV |
|---|---|---|---|---|---|
| Function identity & signature | `FunctionResult` | Tab 1 (Identity & Complexity) | `functions[]` | `Function Details` | Base columns |
| Structured parameters | `ParameterInfo` (`parameters_info`) | Tab 2 (Parameters & Return) | `parameters_info` | `Parameters` sheet | `Metadata JSON` |
| Return types | `ReturnTypeInfo` (`return_type_info`) | Tab 2 (Parameters & Return) | `return_type_info` | `Function Metadata` | `Return Type` + JSON |
| Clang USR | `usr` + `usr_availability` | Tab 1 & Tab 10 | `usr` | `Function Metadata` | `USR` + JSON |
| Source offsets & body | `SourceMetadata` (`declaration_range`, `body_range`, `source_body`) | Tab 3 & Tab 4 (`st.code`) | `source_metadata` (untruncated) | `Function Metadata` & `Source Bodies` | `Metadata JSON` |
| Source-file SHA-256 | `SourceMetadata.file_sha256` | Tab 3 (Source & Provenance) | `source_metadata.file_sha256` | `Function Metadata` & `Source Bodies` | `Source SHA-256` |
| Branch & condition facts | `BranchConditionFact` (`branch_facts`) | Tab 5 (Branches & Conditions) | `branch_facts` | `Branches and Conditions` | `Branch Count` + JSON |
| Macro provenance & case ranges | `MacroProvenanceInfo`, `CaseRangeInfo` | Tab 5 (Branches & Conditions) | `macro_provenance`, `case_range` | `Branches and Conditions` | `Metadata JSON` |
| Function calls & orthogonal dimensions | `FunctionCallDependency` (`dispatch_kind`, `call_resolution_status`, `target_scope`, `definition_presence`) | Tab 6 (Function Calls) | `call_dependencies` | `Function Calls` | `Call Count` + JSON |
| Variable declarations & references | `VariableDependency` (`variable_dependencies`) | Tab 7 (Variables) | `variable_dependencies` | `Variable Dependencies` | `Variable Count` + JSON |
| Type dependencies & typedefs | `TypeDependency` (`type_dependencies`) | Tab 8 (Types) | `type_dependencies` | `Type Dependencies` | `Type Count` + JSON |
| Configuration-specific metadata | `ConfigFunctionMetadata` (`configuration_metadata`) | Tab 9 (Configurations) | `configuration_metadata` | `Function Metadata` (`Configurations`) | `Metadata JSON` |
| Availability & limitations | `MetadataAvailability` + `*_reason` + `warnings` | Tab 10 (Availability & Warnings) | `*_availability`, `*_reason`, `warnings` | `Function Metadata` / `Analysis Warnings` | `Notes` |

## Verification Scope

- Stage 2 structured metadata tests (`tests/test_stage2_metadata.py`)
- Stage 3 & Stage 3B semantic regression tests (`tests/test_stage3_branches_calls.py`, `tests/test_stage3b_remediation.py`)
- Stage 4 variable and type dependency tests (`tests/test_stage4_vars_types.py`)
- Stage 5 UI & export tests (`tests/test_stage5_ui_exports.py`)
