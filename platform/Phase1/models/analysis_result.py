"""Shared data model. Every analysis path (source code or imported Excel)
is normalised into these structures so the dashboard and reports are
independent of where the numbers came from."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional


class Language(str, Enum):
    C = "C"
    CPP = "C++"
    # Defined but NOT enabled in this release (see core/language_detector.py for how to enable it).
    PYTHON = "Python"


class ThresholdStatus(str, Enum):
    WITHIN = "Within Threshold"
    EXCEEDS = "Exceeds Threshold"
    NOT_ANALYZED = "Not Analyzed"
    WARNING = "Analysis Warning"


class AnalysisStatus(str, Enum):
    """Quality of the analysis itself. Deliberately separate from the score."""
    SUCCESS = "Successful"
    WARNING = "Warning"
    PARTIAL = "Partial"           # some functions/regions could not be analysed reliably (value withheld)
    UNSUPPORTED = "Unsupported"   # the file/language cannot be analysed by this engine
    FAILED = "Failed"


@dataclass(frozen=True)
class ThresholdConfig:
    """The one complexity threshold. The comparison is fixed: complexity >= value."""
    value: int

    def __post_init__(self) -> None:
        if isinstance(self.value, bool) or not isinstance(self.value, int) or self.value < 1:
            raise ValueError(f"The complexity threshold must be a positive integer, got {self.value!r}")

    def rule_text(self) -> str:
        return f"Exceeds Threshold when complexity >= {self.value}"


class MetadataAvailability(str, Enum):
    """Availability state for each extracted semantic metadata category."""
    AVAILABLE = "available"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True)
class SourceRangeInfo:
    """Byte-offset and line/column span in a single source file.

    Offsets are 0-based UTF-8 byte offsets into the original file on disk,
    using half-open interval semantics ``[start_offset, end_offset)`` where
    ``end_offset`` is the exclusive byte position immediately after the span.
    """
    file: Optional[str] = None
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    start_col: Optional[int] = None
    end_col: Optional[int] = None
    start_offset: Optional[int] = None
    end_offset: Optional[int] = None
    availability: MetadataAvailability = MetadataAvailability.UNAVAILABLE
    reason: Optional[str] = None


@dataclass(frozen=True)
class ParameterInfo:
    """Structured metadata for a single function parameter."""
    index: int
    name: str
    type_spelling: str
    canonical_type: Optional[str] = None
    type_category: str = ""
    is_pointer: bool = False
    is_lvalue_reference: bool = False
    is_rvalue_reference: bool = False
    is_array: bool = False
    is_function_pointer: bool = False
    is_const: bool = False
    is_volatile: bool = False
    is_restrict: bool = False
    pointee_const: bool = False
    pointee_volatile: bool = False
    pointee_restrict: bool = False
    has_default_argument: bool = False
    default_argument: Optional[str] = None
    source_range: Optional[SourceRangeInfo] = None
    availability: MetadataAvailability = MetadataAvailability.AVAILABLE
    reason: Optional[str] = None


@dataclass(frozen=True)
class ReturnTypeInfo:
    """Structured metadata for a function return type."""
    type_spelling: Optional[str] = None
    canonical_type: Optional[str] = None
    type_category: str = ""
    is_pointer: bool = False
    is_lvalue_reference: bool = False
    is_rvalue_reference: bool = False
    is_const: bool = False
    is_volatile: bool = False
    is_restrict: bool = False
    pointee_const: bool = False
    pointee_volatile: bool = False
    pointee_restrict: bool = False
    availability: MetadataAvailability = MetadataAvailability.UNAVAILABLE
    reason: Optional[str] = None


@dataclass(frozen=True)
class SourceMetadata:
    """Original source provenance for a function (SHA-256, extents, and exact body)."""
    file_sha256: Optional[str] = None
    declaration_range: Optional[SourceRangeInfo] = None
    body_range: Optional[SourceRangeInfo] = None
    source_body: Optional[str] = None
    has_body: bool = False
    is_macro_expanded: bool = False
    body_availability: MetadataAvailability = MetadataAvailability.UNAVAILABLE
    body_reason: Optional[str] = None
    sha256_availability: MetadataAvailability = MetadataAvailability.UNAVAILABLE
    sha256_reason: Optional[str] = None


class CallResolutionKind(str, Enum):
    """Legacy combined classification of a function call target resolution."""
    DIRECT = "direct"
    VIRTUAL_DISPATCH_POSSIBLE = "virtual_dispatch_possible"
    INDIRECT = "indirect"
    UNRESOLVED = "unresolved"
    EXTERNAL = "external"


class SourceOriginKind(str, Enum):
    """Source-origin classification for branch and condition facts."""
    MAIN_SOURCE = "main_source"
    PROJECT_HEADER = "project_header"
    PROJECT_MACRO = "project_macro"
    SYSTEM_HEADER_MACRO = "system_header_macro"
    COMMAND_LINE_MACRO = "command_line_macro"
    COMPILER_BUILTIN = "compiler_builtin"
    UNKNOWN = "unknown"


class CcnContributionStatus(str, Enum):
    """Relationship between an AST branch/condition fact and the existing CCN counter."""
    COUNTED = "counted"
    EXCLUDED_BY_EXISTING_CONVENTION = "excluded_by_existing_convention"
    NOT_RECONCILED = "not_reconciled"
    UNKNOWN = "unknown"


class CallOperationKind(str, Enum):
    """Kind of call or allocation/deallocation operation."""
    FUNCTION_CALL = "function_call"
    CONSTRUCTOR_CALL = "constructor_call"
    OPERATOR_CALL = "operator_call"
    ALLOCATION_EXPRESSION = "allocation_expression"
    DEALLOCATION_EXPRESSION = "deallocation_expression"


class CallDispatchKind(str, Enum):
    """Orthogonal dispatch mechanism dimension."""
    DIRECT = "direct"
    VIRTUAL = "virtual"
    INDIRECT = "indirect"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


class CallResolutionStatus(str, Enum):
    """Orthogonal symbol resolution status dimension."""
    RESOLVED = "resolved"
    PARTIAL = "partial"
    UNRESOLVED = "unresolved"
    NOT_APPLICABLE = "not_applicable"


class CallTargetScope(str, Enum):
    """Orthogonal target scope dimension."""
    PROJECT = "project"
    SYSTEM = "system"
    THIRD_PARTY = "third_party"
    BUILTIN = "builtin"
    UNKNOWN = "unknown"


class DefinitionPresence(str, Enum):
    """Orthogonal definition-availability dimension."""
    DEFINITION_IN_TRANSLATION_UNIT = "definition_in_translation_unit"
    DEFINITION_IN_ANALYZED_INPUTS = "definition_in_analyzed_inputs"
    DECLARATION_ONLY_OUTSIDE_ANALYZED_INPUTS = "declaration_only_outside_analyzed_inputs"
    NOT_FOUND_IN_ANALYZED_INPUTS = "not_found_in_analyzed_inputs"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True)
class MacroProvenanceInfo:
    """Macro spelling, expansion, definition, and argument provenance."""
    is_macro_expanded: bool = False
    macro_name: Optional[str] = None
    origin: SourceOriginKind = SourceOriginKind.UNKNOWN
    spelling_range: Optional[SourceRangeInfo] = None
    expansion_range: Optional[SourceRangeInfo] = None
    macro_definition_range: Optional[SourceRangeInfo] = None
    condition_in_macro_body: Optional[bool] = None
    condition_in_macro_argument: Optional[bool] = None
    argument_range: Optional[SourceRangeInfo] = None
    argument_text: Optional[str] = None


@dataclass(frozen=True)
class CaseRangeInfo:
    """GNU case-range lower/upper expressions and evaluated bounds."""
    is_range: bool = False
    lower_expr: Optional[str] = None
    upper_expr: Optional[str] = None
    lower_value: Optional[int] = None
    upper_value: Optional[int] = None
    ellipsis_range: Optional[SourceRangeInfo] = None
    availability: MetadataAvailability = MetadataAvailability.AVAILABLE
    reason: Optional[str] = None


@dataclass(frozen=True)
class ConditionSourceInfo:
    """Source text and span of a branch/loop/ternary/logical condition."""
    text: Optional[str] = None
    source_range: Optional[SourceRangeInfo] = None
    is_macro_expanded: bool = False
    origin: SourceOriginKind = SourceOriginKind.UNKNOWN
    macro_provenance: Optional[MacroProvenanceInfo] = None
    availability: MetadataAvailability = MetadataAvailability.UNAVAILABLE
    reason: Optional[str] = None


@dataclass(frozen=True)
class BranchConditionFact:
    """Structured AST branch or condition fact (not a CFG edge or new CCN rule)."""
    fact_id: str
    construct_kind: str
    function_id: Optional[str] = None
    condition: Optional[ConditionSourceInfo] = None
    source_range: Optional[SourceRangeInfo] = None
    body_range: Optional[SourceRangeInfo] = None
    parent_fact_id: Optional[str] = None
    child_fact_ids: List[str] = field(default_factory=list)
    associated_info: Optional[str] = None
    configuration: Optional[str] = None
    origin: SourceOriginKind = SourceOriginKind.UNKNOWN
    macro_provenance: Optional[MacroProvenanceInfo] = None
    case_range: Optional[CaseRangeInfo] = None
    ccn_status: CcnContributionStatus = CcnContributionStatus.UNKNOWN
    is_compile_time: bool = False
    counts_as_ccn_decision: bool = False
    excluded_from_ccn: bool = False
    exclusion_reason: Optional[str] = None
    availability: MetadataAvailability = MetadataAvailability.AVAILABLE
    reason: Optional[str] = None


@dataclass(frozen=True)
class AllocationExpressionInfo:
    """Details for C++ new/delete allocation and deallocation expressions."""
    is_allocation: bool = True
    is_array: bool = False
    allocated_type: Optional[str] = None
    is_placement: bool = False
    selected_operator_name: Optional[str] = None
    selected_operator_usr: Optional[str] = None
    associated_constructor_name: Optional[str] = None
    associated_constructor_usr: Optional[str] = None
    constructor_available: Optional[bool] = None


@dataclass(frozen=True)
class CallTargetInfo:
    """Target identity and classification flags for a call site."""
    callee_name: str = ""
    qualified_name: Optional[str] = None
    callee_usr: Optional[str] = None
    referenced_kind: Optional[str] = None
    declaration_range: Optional[SourceRangeInfo] = None
    definition_range: Optional[SourceRangeInfo] = None
    has_definition_observed: bool = False
    definition_reason: Optional[str] = None
    is_member_call: bool = False
    is_constructor_call: bool = False
    is_operator_call: bool = False
    is_virtual_dispatch_possible: bool = False
    is_external: bool = False
    is_lambda_call: bool = False


@dataclass(frozen=True)
class FunctionCallDependency:
    """Structured function call dependency record."""
    call_id: str
    caller_function_id: Optional[str] = None
    call_expr_kind: str = ""
    operation_kind: CallOperationKind = CallOperationKind.FUNCTION_CALL
    dispatch_kind: CallDispatchKind = CallDispatchKind.UNKNOWN
    call_resolution_status: CallResolutionStatus = CallResolutionStatus.UNRESOLVED
    target_scope: CallTargetScope = CallTargetScope.UNKNOWN
    definition_presence: DefinitionPresence = DefinitionPresence.UNKNOWN
    classification: CallResolutionKind = CallResolutionKind.UNRESOLVED
    target: CallTargetInfo = field(default_factory=CallTargetInfo)
    allocation_info: Optional[AllocationExpressionInfo] = None
    argument_count: int = 0
    source_range: Optional[SourceRangeInfo] = None
    configuration: Optional[str] = None
    resolution_status: MetadataAvailability = MetadataAvailability.UNAVAILABLE
    reason: Optional[str] = None
    ownership_resolved: bool = True


class VariableUsageKind(str, Enum):
    """AST-level usage kind for a variable reference."""
    DECLARATION = "declaration"
    READ = "read"
    WRITE = "write"
    READ_WRITE = "read_write"
    ADDRESS_TAKEN = "address_taken"
    DEREFERENCE = "dereference"
    ARRAY_INDEX = "array_index"
    MEMBER_ACCESS = "member_access"
    CONDITION_USE = "condition_use"
    CALL_ARGUMENT = "call_argument"
    LAMBDA_CAPTURE = "lambda_capture"
    UNKNOWN = "unknown"


class VariableScopeKind(str, Enum):
    """Storage and lexical scope classification for a variable declaration."""
    PARAMETER = "parameter"
    LOCAL = "local"
    GLOBAL = "global"
    STATIC_LOCAL = "static_local"
    STATIC_GLOBAL = "static_global"
    MEMBER = "member"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class VariableDeclarationInfo:
    """Identity and type metadata for a variable or field declaration."""
    name: str
    usr: Optional[str] = None
    decl_kind: str = ""
    type_spelling: str = ""
    canonical_type: Optional[str] = None
    scope: VariableScopeKind = VariableScopeKind.UNKNOWN
    storage_class: Optional[str] = None
    is_array: bool = False
    is_pointer: bool = False
    is_reference: bool = False
    is_typedef: bool = False
    is_auto: bool = False
    ownership: CallTargetScope = CallTargetScope.UNKNOWN
    declaration_range: Optional[SourceRangeInfo] = None


@dataclass(frozen=True)
class VariableReferenceInfo:
    """Single reference/usage site of a variable within a function."""
    usage_kind: VariableUsageKind = VariableUsageKind.UNKNOWN
    used_in_condition: bool = False
    source_range: Optional[SourceRangeInfo] = None
    is_macro_expanded: bool = False


@dataclass(frozen=True)
class VariableDependency:
    """Structured variable dependency (declaration + all references in the enclosing function)."""
    dependency_id: str
    declaration: VariableDeclarationInfo
    function_id: Optional[str] = None
    references: List[VariableReferenceInfo] = field(default_factory=list)
    configuration: Optional[str] = None
    resolution_status: MetadataAvailability = MetadataAvailability.AVAILABLE
    availability: MetadataAvailability = MetadataAvailability.AVAILABLE
    reason: Optional[str] = None


@dataclass(frozen=True)
class TypeReferenceInfo:
    """Where a type is used within a function."""
    context_kind: str = ""
    source_range: Optional[SourceRangeInfo] = None


@dataclass(frozen=True)
class TypeDependency:
    """Structured type dependency with alias/canonical/template/inheritance details."""
    dependency_id: str
    type_spelling: str
    function_id: Optional[str] = None
    canonical_type: Optional[str] = None
    type_category: str = ""
    decl_name: Optional[str] = None
    decl_usr: Optional[str] = None
    is_typedef: bool = False
    underlying_type: Optional[str] = None
    pointer_depth: int = 0
    reference_kind: Optional[str] = None
    is_const: bool = False
    is_volatile: bool = False
    is_restrict: bool = False
    is_array: bool = False
    array_size: Optional[int] = None
    template_arguments: List[str] = field(default_factory=list)
    base_classes: List[str] = field(default_factory=list)
    is_incomplete: bool = False
    declaration_range: Optional[SourceRangeInfo] = None
    references: List[TypeReferenceInfo] = field(default_factory=list)
    ownership: CallTargetScope = CallTargetScope.UNKNOWN
    configuration: Optional[str] = None
    resolution_status: MetadataAvailability = MetadataAvailability.AVAILABLE
    availability: MetadataAvailability = MetadataAvailability.AVAILABLE
    reason: Optional[str] = None


@dataclass(frozen=True)
class ConfigFunctionMetadata:
    """Configuration-specific metadata snapshot preserved when identical CCN rows are merged."""
    configuration: str
    usr: Optional[str] = None
    usr_availability: MetadataAvailability = MetadataAvailability.UNAVAILABLE
    usr_reason: Optional[str] = None
    parameters_info: List[ParameterInfo] = field(default_factory=list)
    parameters_availability: MetadataAvailability = MetadataAvailability.UNAVAILABLE
    parameters_reason: Optional[str] = None
    return_type_info: Optional[ReturnTypeInfo] = None
    source_metadata: Optional[SourceMetadata] = None
    branch_facts: List[BranchConditionFact] = field(default_factory=list)
    branch_facts_availability: MetadataAvailability = MetadataAvailability.NOT_APPLICABLE
    branch_facts_reason: Optional[str] = None
    call_dependencies: List[FunctionCallDependency] = field(default_factory=list)
    call_dependencies_availability: MetadataAvailability = MetadataAvailability.NOT_APPLICABLE
    call_dependencies_reason: Optional[str] = None
    # Stage 4 structured variable and type dependencies:
    variable_dependencies: List[VariableDependency] = field(default_factory=list)
    variable_dependencies_availability: MetadataAvailability = MetadataAvailability.NOT_APPLICABLE
    variable_dependencies_reason: Optional[str] = None
    type_dependencies: List[TypeDependency] = field(default_factory=list)
    type_dependencies_availability: MetadataAvailability = MetadataAvailability.NOT_APPLICABLE
    type_dependencies_reason: Optional[str] = None
    variable_dependencies: List[VariableDependency] = field(default_factory=list)
    variable_dependencies_availability: MetadataAvailability = MetadataAvailability.NOT_APPLICABLE
    variable_dependencies_reason: Optional[str] = None
    type_dependencies: List[TypeDependency] = field(default_factory=list)
    type_dependencies_availability: MetadataAvailability = MetadataAvailability.NOT_APPLICABLE
    type_dependencies_reason: Optional[str] = None


@dataclass
class FunctionResult:
    file: Optional[str]
    function: str
    ccn: Optional[int]
    language: Optional[str]
    engine: str
    analysis_status: AnalysisStatus = AnalysisStatus.SUCCESS
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    nloc: Optional[int] = None
    parameters: Optional[int] = None
    token_count: Optional[int] = None
    long_name: Optional[str] = None
    warnings: List[str] = field(default_factory=list)
    threshold_status: ThresholdStatus = ThresholdStatus.NOT_ANALYZED
    # Compiler-aware engine only (None for imported Excel rows):
    signature: Optional[str] = None             # qualified name + parameter types
    function_id: Optional[str] = None           # stable identity: file | language | signature [| configuration]
    configuration: Optional[str] = None         # build configuration the value belongs to
    kind: Optional[str] = None                  # function | method | constructor | destructor | conversion | lambda
    notes: List[str] = field(default_factory=list)     # informational (e.g. macro-contributed decisions)
    origin: str = "source"                      # "source" | "excel"
    # Excel only: untouched row as found in the report, and metrics imported
    # from it (kept apart from values we computed ourselves).
    original_data: Dict[str, Any] = field(default_factory=dict)
    imported_threshold: Optional[float] = None
    # Stage 2 structured identity, parameter, return-type and source-provenance metadata:
    usr: Optional[str] = None
    usr_availability: MetadataAvailability = MetadataAvailability.NOT_APPLICABLE
    usr_reason: Optional[str] = None
    parameters_info: List[ParameterInfo] = field(default_factory=list)
    parameters_availability: MetadataAvailability = MetadataAvailability.NOT_APPLICABLE
    parameters_reason: Optional[str] = None
    return_type_info: Optional[ReturnTypeInfo] = None
    source_metadata: Optional[SourceMetadata] = None
    configuration_metadata: Dict[str, ConfigFunctionMetadata] = field(default_factory=dict)
    # Stage 3 structured branch/condition facts and call dependencies:
    branch_facts: List[BranchConditionFact] = field(default_factory=list)
    branch_facts_availability: MetadataAvailability = MetadataAvailability.NOT_APPLICABLE
    branch_facts_reason: Optional[str] = None
    call_dependencies: List[FunctionCallDependency] = field(default_factory=list)
    call_dependencies_availability: MetadataAvailability = MetadataAvailability.NOT_APPLICABLE
    call_dependencies_reason: Optional[str] = None
    # Stage 4 structured variable and type dependencies:
    variable_dependencies: List[VariableDependency] = field(default_factory=list)
    variable_dependencies_availability: MetadataAvailability = MetadataAvailability.NOT_APPLICABLE
    variable_dependencies_reason: Optional[str] = None
    type_dependencies: List[TypeDependency] = field(default_factory=list)
    type_dependencies_availability: MetadataAvailability = MetadataAvailability.NOT_APPLICABLE
    type_dependencies_reason: Optional[str] = None


@dataclass
class StagedFile:
    display_path: str        # relative path shown to the user
    disk_path: Path          # location inside the temporary workspace
    language: Language
    size: int
    warnings: List[str] = field(default_factory=list)
    # Ambiguous headers (.h): True when the project gives no reliable evidence whether the header
    # is C or C++. Such a header is then analysed in the language the user selected (see below).
    header_ambiguous: bool = False
    language_basis: str = ""             # how ``language`` was decided (shown to the user)
    # Languages the header is actually compiled as by the including sources (empty = not known yet).
    header_languages: List[Language] = field(default_factory=list)

    def effective_language(self, selected) -> Language:
        """Language the file is analysed (and reported) as under the user's language selection.
        Only an ambiguous header depends on the selection: C++ when C++ alone is selected,
        otherwise C."""
        if not self.header_ambiguous:
            return self.language
        return Language.CPP if set(selected) == {Language.CPP} else Language.C

    def is_selectable(self, selected) -> bool:
        """Is the file offered for analysis under the user's language selection? An ambiguous
        header is offered whenever C or C++ is selected; any other file only for its language."""
        selected = set(selected)
        if self.header_ambiguous:
            return bool(selected & {Language.C, Language.CPP})
        if self.header_languages:                     # a header with real C and/or C++ contexts
            return bool(selected & set(self.header_languages))
        return self.language in selected


@dataclass
class SkippedFile:
    path: str
    reason: str
    category: str            # unsupported | ignored | invalid | too_large | unsafe | not_selected


@dataclass
class FileResult:
    path: str
    language: Optional[str]
    status: AnalysisStatus
    function_count: int = 0
    warnings: List[str] = field(default_factory=list)
    error: Optional[str] = None
    duration_s: float = 0.0
    build_basis: Optional[str] = None            # how the build configuration was known (never "exact" if unknown)
    configurations: List[str] = field(default_factory=list)
    source_sha256: Optional[str] = None


@dataclass
class AnalysisRun:
    project_name: str
    origin: str                                   # "source" | "excel"
    engine: str
    engine_version: str
    created_at: datetime
    selected_languages: List[str] = field(default_factory=list)
    files_uploaded: int = 0
    file_results: List[FileResult] = field(default_factory=list)
    functions: List[FunctionResult] = field(default_factory=list)
    skipped: List[SkippedFile] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    duration_s: float = 0.0
    details: Dict[str, Any] = field(default_factory=dict)   # e.g. Excel sheet info

    @property
    def files_analyzed(self) -> int:
        return sum(1 for f in self.file_results if f.status != AnalysisStatus.FAILED)

    @property
    def files_failed(self) -> int:
        return sum(1 for f in self.file_results if f.status == AnalysisStatus.FAILED)
