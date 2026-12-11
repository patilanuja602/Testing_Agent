"""Read-only semantic metadata collector for Stage 2.

Collects structured parameter metadata, return type metadata, Clang USR,
precise source ranges (byte offsets + line/col), original function body,
and original source-file SHA-256 from an already-parsed libclang
TranslationUnit without modifying ``_Counter``, ``_walk()``, or any
cyclomatic-complexity counting state.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import clang.cindex as ci

from core.complexity.semantic_collector import (
    _loc_parts,
    _make_any_file_range,
    _real,
    collect_branches_and_calls,
)
from models.analysis_result import (
    BranchConditionFact,
    FunctionCallDependency,
    MetadataAvailability,
    ParameterInfo,
    ReturnTypeInfo,
    SourceMetadata,
    SourceRangeInfo,
    TypeDependency,
    VariableDeclarationInfo,
    VariableDependency,
)

_ARRAY_KINDS = {
    ci.TypeKind.CONSTANTARRAY,
    ci.TypeKind.INCOMPLETEARRAY,
    ci.TypeKind.VARIABLEARRAY,
    ci.TypeKind.DEPENDENTSIZEDARRAY,
}

_BUILTIN_KINDS = {
    k for k in (
        getattr(ci.TypeKind, name, None)
        for name in (
            "BOOL", "CHAR_U", "UCHAR", "CHAR16", "CHAR32", "USHORT", "UINT",
            "ULONG", "ULONGLONG", "UINT128", "CHAR_S", "SCHAR", "WCHAR",
            "SHORT", "INT", "LONG", "LONGLONG", "INT128", "FLOAT", "DOUBLE",
            "LONGDOUBLE", "FLOAT128", "HALF", "FLOAT16", "NULLPTR",
        )
    ) if k is not None
}

_TYPE_CHILD_KINDS = {
    ci.CursorKind.TYPE_REF,
    ci.CursorKind.TEMPLATE_REF,
    ci.CursorKind.NAMESPACE_REF,
    ci.CursorKind.CXX_BASE_SPECIFIER,
    ci.CursorKind.PARM_DECL,
}


@dataclass
class RawFunctionMetadata:
    """Internal metadata attached to a RawFunction by the read-only collector."""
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
    variable_dependencies: List[VariableDependency] = field(default_factory=list)
    variable_dependencies_availability: MetadataAvailability = MetadataAvailability.NOT_APPLICABLE
    variable_dependencies_reason: Optional[str] = None
    type_dependencies: List[TypeDependency] = field(default_factory=list)
    type_dependencies_availability: MetadataAvailability = MetadataAvailability.NOT_APPLICABLE
    type_dependencies_reason: Optional[str] = None


def compute_file_sha256(
    path: str,
    cache: Optional[Dict[str, Tuple[Optional[str], MetadataAvailability, Optional[str], bytes]]] = None,
) -> Tuple[Optional[str], MetadataAvailability, Optional[str], bytes]:
    """Compute SHA-256 of the raw original file bytes once per file."""
    real = _real(path)
    if cache is not None and real in cache:
        return cache[real]
    try:
        raw_bytes = Path(real).read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        entry = (digest, MetadataAvailability.AVAILABLE, None, raw_bytes)
    except OSError as exc:
        entry = (None, MetadataAvailability.UNAVAILABLE, f"Could not read source file: {exc}", b"")
    if cache is not None and real:
        cache[real] = entry
    return entry


def _classify_type(t: Optional[ci.Type]) -> Dict[str, object]:
    """Classify a libclang Type into category, pointer/ref/array flags, and qualifiers."""
    if t is None or t.kind == ci.TypeKind.INVALID:
        return {
            "type_spelling": None,
            "canonical_type": None,
            "type_category": "unavailable",
            "is_pointer": False,
            "is_lvalue_reference": False,
            "is_rvalue_reference": False,
            "is_array": False,
            "is_function_pointer": False,
            "is_const": False,
            "is_volatile": False,
            "is_restrict": False,
            "pointee_const": False,
            "pointee_volatile": False,
            "pointee_restrict": False,
        }

    canon = t.get_canonical()
    tk = t.kind
    ck = canon.kind if canon is not None else tk

    is_lvalue_ref = tk == ci.TypeKind.LVALUEREFERENCE or ck == ci.TypeKind.LVALUEREFERENCE
    is_rvalue_ref = tk == ci.TypeKind.RVALUEREFERENCE or ck == ci.TypeKind.RVALUEREFERENCE
    is_array = tk in _ARRAY_KINDS or ck in _ARRAY_KINDS
    is_pointer = tk in (ci.TypeKind.POINTER, ci.TypeKind.BLOCKPOINTER, ci.TypeKind.MEMBERPOINTER) or \
        ck in (ci.TypeKind.POINTER, ci.TypeKind.BLOCKPOINTER, ci.TypeKind.MEMBERPOINTER)

    pointee = None
    if is_pointer or is_lvalue_ref or is_rvalue_ref:
        try:
            p = t.get_pointee()
            if p is not None and p.kind != ci.TypeKind.INVALID:
                pointee = p
        except Exception:  # noqa: BLE001
            pointee = None

    is_function_pointer = False
    if is_pointer and pointee is not None:
        try:
            pk = pointee.get_canonical().kind
            if pk in (ci.TypeKind.FUNCTIONPROTO, ci.TypeKind.FUNCTIONNOPROTO):
                is_function_pointer = True
        except Exception:  # noqa: BLE001
            pass

    if is_function_pointer:
        category = "function_pointer"
    elif is_lvalue_ref:
        category = "lvalue_reference"
    elif is_rvalue_ref:
        category = "rvalue_reference"
    elif is_array:
        category = "array"
    elif is_pointer:
        category = "pointer"
    elif tk == ci.TypeKind.TYPEDEF or (
        tk == ci.TypeKind.ELABORATED and t.get_declaration().kind in (ci.CursorKind.TYPEDEF_DECL, ci.CursorKind.TYPE_ALIAS_DECL)
    ):
        category = "typedef"
    elif ck == ci.TypeKind.VOID:
        category = "void"
    elif ck in _BUILTIN_KINDS:
        category = "builtin"
    elif ck == ci.TypeKind.RECORD:
        category = "record"
    elif ck == ci.TypeKind.ENUM:
        category = "enum"
    elif tk == ci.TypeKind.ELABORATED:
        category = "elaborated"
    elif ck == ci.TypeKind.UNEXPOSED:
        category = "template_type"
    else:
        category = ck.name.lower()

    return {
        "type_spelling": t.spelling,
        "canonical_type": canon.spelling if canon is not None else None,
        "type_category": category,
        "is_pointer": is_pointer,
        "is_lvalue_reference": is_lvalue_ref,
        "is_rvalue_reference": is_rvalue_ref,
        "is_array": is_array,
        "is_function_pointer": is_function_pointer,
        "is_const": bool(t.is_const_qualified()),
        "is_volatile": bool(t.is_volatile_qualified()),
        "is_restrict": bool(t.is_restrict_qualified()),
        "pointee_const": bool(pointee.is_const_qualified()) if pointee is not None else False,
        "pointee_volatile": bool(pointee.is_volatile_qualified()) if pointee is not None else False,
        "pointee_restrict": bool(pointee.is_restrict_qualified()) if pointee is not None else False,
    }


def _make_range(ext: ci.SourceRange, expected_file: str, file_len: int) -> SourceRangeInfo:
    """Build a SourceRangeInfo ensuring both endpoints belong to ``expected_file``."""
    s_file, sl, sc, s_off = _loc_parts(ext.start)
    e_file, el, ec, e_off = _loc_parts(ext.end)
    if not s_file or not e_file or s_file != expected_file or e_file != expected_file:
        return SourceRangeInfo(
            availability=MetadataAvailability.UNAVAILABLE,
            reason="Source range spans macro-expanded or external file locations",
        )
    if s_off < 0 or e_off < s_off or e_off > file_len:
        return SourceRangeInfo(
            availability=MetadataAvailability.UNAVAILABLE,
            reason="Source offsets are outside the file bounds",
        )
    return SourceRangeInfo(
        file=expected_file,
        start_line=sl,
        end_line=el,
        start_col=sc,
        end_col=ec,
        start_offset=s_off,
        end_offset=e_off,
        availability=MetadataAvailability.AVAILABLE,
    )


def _extract_default_argument(parm_cursor: ci.Cursor, expected_file: str, file_bytes: bytes) -> Tuple[bool, Optional[str]]:
    """Extract default argument expression text if present on a PARM_DECL."""
    expr_children = [
        ch for ch in parm_cursor.get_children()
        if ch.kind not in _TYPE_CHILD_KINDS and not ch.kind.is_attribute()
        and (ch.kind.is_expression() or ch.kind == ci.CursorKind.UNEXPOSED_EXPR)
    ]
    if not expr_children:
        return False, None
    expr = expr_children[-1]
    rng = _make_range(expr.extent, expected_file, len(file_bytes))
    if rng.availability is MetadataAvailability.AVAILABLE and rng.start_offset is not None and rng.end_offset is not None:
        text = file_bytes[rng.start_offset:rng.end_offset].decode("utf-8", errors="replace").strip()
        if text:
            return True, text
    return True, None


def collect_parameters(
    cursor: ci.Cursor,
    expected_file: str,
    file_bytes: bytes,
) -> Tuple[List[ParameterInfo], MetadataAvailability, Optional[str]]:
    """Extract structured ParameterInfo list from a function/lambda cursor."""
    params: List[ParameterInfo] = []
    idx = 0
    for ch in cursor.get_children():
        if ch.kind != ci.CursorKind.PARM_DECL:
            continue
        info = _classify_type(ch.type)
        has_default, default_text = _extract_default_argument(ch, expected_file, file_bytes)
        p_range = _make_range(ch.extent, expected_file, len(file_bytes))
        params.append(ParameterInfo(
            index=idx,
            name=ch.spelling or "",
            type_spelling=str(info["type_spelling"] or ""),
            canonical_type=info["canonical_type"],  # type: ignore[arg-type]
            type_category=str(info["type_category"]),
            is_pointer=bool(info["is_pointer"]),
            is_lvalue_reference=bool(info["is_lvalue_reference"]),
            is_rvalue_reference=bool(info["is_rvalue_reference"]),
            is_array=bool(info["is_array"]),
            is_function_pointer=bool(info["is_function_pointer"]),
            is_const=bool(info["is_const"]),
            is_volatile=bool(info["is_volatile"]),
            is_restrict=bool(info["is_restrict"]),
            pointee_const=bool(info["pointee_const"]),
            pointee_volatile=bool(info["pointee_volatile"]),
            pointee_restrict=bool(info["pointee_restrict"]),
            has_default_argument=has_default,
            default_argument=default_text,
            source_range=p_range,
            availability=MetadataAvailability.AVAILABLE if info["type_spelling"] else MetadataAvailability.PARTIAL,
        ))
        idx += 1
    return params, MetadataAvailability.AVAILABLE, None


def collect_return_type(
    cursor: ci.Cursor,
    kind: str,
    existing_return_type: str = "",
) -> ReturnTypeInfo:
    """Extract structured ReturnTypeInfo from a function/method/lambda cursor."""
    if kind in ("constructor", "destructor"):
        return ReturnTypeInfo(
            type_spelling=None,
            canonical_type=None,
            type_category="not_applicable",
            availability=MetadataAvailability.NOT_APPLICABLE,
            reason=f"Return type is not applicable to {kind}s",
        )
    rt = None
    if cursor.kind == ci.CursorKind.LAMBDA_EXPR:
        # Try finding the lambda call operator's result type
        for ch in cursor.get_children():
            if ch.kind == ci.CursorKind.CXX_METHOD:
                rt = ch.result_type
                break
        if rt is None or rt.kind == ci.TypeKind.INVALID:
            try:
                rt = cursor.type.get_result()
            except Exception:  # noqa: BLE001
                rt = None
    else:
        rt = cursor.result_type

    if rt is None or rt.kind == ci.TypeKind.INVALID:
        if existing_return_type:
            return ReturnTypeInfo(
                type_spelling=existing_return_type,
                canonical_type=None,
                type_category="other",
                availability=MetadataAvailability.PARTIAL,
                reason="Only raw return type spelling was available",
            )
        return ReturnTypeInfo(
            availability=MetadataAvailability.UNAVAILABLE,
            reason="Return type could not be resolved from Clang cursor",
        )

    info = _classify_type(rt)
    return ReturnTypeInfo(
        type_spelling=info["type_spelling"],  # type: ignore[arg-type]
        canonical_type=info["canonical_type"],  # type: ignore[arg-type]
        type_category=str(info["type_category"]),
        is_pointer=bool(info["is_pointer"]),
        is_lvalue_reference=bool(info["is_lvalue_reference"]),
        is_rvalue_reference=bool(info["is_rvalue_reference"]),
        is_const=bool(info["is_const"]),
        is_volatile=bool(info["is_volatile"]),
        is_restrict=bool(info["is_restrict"]),
        pointee_const=bool(info["pointee_const"]),
        pointee_volatile=bool(info["pointee_volatile"]),
        pointee_restrict=bool(info["pointee_restrict"]),
        availability=MetadataAvailability.AVAILABLE,
    )


def _find_body_cursor(cursor: ci.Cursor) -> Optional[ci.Cursor]:
    K = ci.CursorKind
    for ch in cursor.get_children():
        if ch.kind in (K.COMPOUND_STMT, K.CXX_TRY_STMT):
            return ch
    return None


def collect_function_metadata(
    cursor: ci.Cursor,
    *,
    kind: str,
    file_path: str,
    existing_usr: str = "",
    existing_return_type: str = "",
    sha256_cache: Optional[Dict[str, Tuple[Optional[str], MetadataAvailability, Optional[str], bytes]]] = None,
    project_files: Optional[Set[str]] = None,
    main_file: str = "",
    project_defined_usrs: Optional[Set[str]] = None,
    macro_inst: Optional[Dict[Tuple[str, int], str]] = None,
    macro_def_file: Optional[Dict[str, Optional[str]]] = None,
    macro_def_ranges: Optional[Dict[str, SourceRangeInfo]] = None,
    macro_inv_ranges: Optional[Dict[Tuple[str, int], Tuple[int, int]]] = None,
    callee_cache: Optional[Dict[int, tuple]] = None,
    var_decl_cache: Optional[Dict[int, VariableDeclarationInfo]] = None,
    type_cache: Optional[Dict[Tuple[str, str], dict]] = None,
    is_cpp: bool = True,
) -> RawFunctionMetadata:
    """Collect all Stage 2 read-only metadata for a single function/lambda/declaration cursor."""
    real_file = _real(file_path)
    digest, sha_avail, sha_reason, file_bytes = compute_file_sha256(real_file, sha256_cache)

    usr_val = existing_usr or (cursor.get_usr() or "")
    if usr_val:
        usr_avail = MetadataAvailability.AVAILABLE
        usr_reason = None
    else:
        usr_avail = MetadataAvailability.UNAVAILABLE
        usr_reason = "Clang did not produce a USR for this entity"

    params, p_avail, p_reason = collect_parameters(cursor, real_file, file_bytes)
    ret_info = collect_return_type(cursor, kind, existing_return_type)

    decl_range = _make_range(cursor.extent, real_file, len(file_bytes))
    body_cursor = _find_body_cursor(cursor)
    if body_cursor is None:
        source_meta = SourceMetadata(
            file_sha256=digest,
            declaration_range=decl_range,
            body_range=SourceRangeInfo(
                availability=MetadataAvailability.NOT_APPLICABLE,
                reason="Function declaration has no body",
            ),
            source_body=None,
            has_body=False,
            is_macro_expanded=False,
            body_availability=MetadataAvailability.NOT_APPLICABLE,
            body_reason="Function declaration has no body",
            sha256_availability=sha_avail,
            sha256_reason=sha_reason,
        )
    else:
        body_range = _make_range(body_cursor.extent, real_file, len(file_bytes))
        if body_range.availability is not MetadataAvailability.AVAILABLE:
            source_meta = SourceMetadata(
                file_sha256=digest,
                declaration_range=decl_range,
                body_range=body_range,
                source_body=None,
                has_body=True,
                is_macro_expanded=True,
                body_availability=MetadataAvailability.UNAVAILABLE,
                body_reason=body_range.reason or "Function body source range is unavailable",
                sha256_availability=sha_avail,
                sha256_reason=sha_reason,
            )
        else:
            assert body_range.start_offset is not None and body_range.end_offset is not None
            body_text = file_bytes[body_range.start_offset:body_range.end_offset].decode("utf-8", errors="replace")
            stripped = body_text.strip()
            macro_partial = not (stripped.endswith("}") and (stripped.startswith("{") or stripped.startswith("try")))
            source_meta = SourceMetadata(
                file_sha256=digest,
                declaration_range=decl_range,
                body_range=body_range,
                source_body=body_text,
                has_body=True,
                is_macro_expanded=macro_partial,
                body_availability=MetadataAvailability.PARTIAL if macro_partial else MetadataAvailability.AVAILABLE,
                body_reason="Function body extent is macro-expanded or non-contiguous" if macro_partial else None,
                sha256_availability=sha_avail,
                sha256_reason=sha_reason,
            )

    if source_meta.has_body:
        (
            b_facts, b_avail, b_reason,
            c_deps, c_avail, c_reason,
            v_deps, v_avail, v_reason,
            t_deps, t_avail, t_reason,
        ) = collect_branches_and_calls(
            cursor,
            real_file,
            file_bytes,
            main_file=main_file,
            project_files=project_files,
            project_defined_usrs=project_defined_usrs,
            macro_inst=macro_inst,
            macro_def_file=macro_def_file,
            macro_def_ranges=macro_def_ranges,
            macro_inv_ranges=macro_inv_ranges,
            callee_cache=callee_cache,
            var_decl_cache=var_decl_cache,
            type_cache=type_cache,
            is_cpp=is_cpp,
        )
    else:
        b_facts, b_avail, b_reason = [], MetadataAvailability.NOT_APPLICABLE, "Function declaration has no body"
        c_deps, c_avail, c_reason = [], MetadataAvailability.NOT_APPLICABLE, "Function declaration has no body"
        v_deps, v_avail, v_reason = [], MetadataAvailability.NOT_APPLICABLE, "Function declaration has no body"
        t_deps, t_avail, t_reason = [], MetadataAvailability.NOT_APPLICABLE, "Function declaration has no body"

    return RawFunctionMetadata(
        usr=usr_val or None,
        usr_availability=usr_avail,
        usr_reason=usr_reason,
        parameters_info=params,
        parameters_availability=p_avail,
        parameters_reason=p_reason,
        return_type_info=ret_info,
        source_metadata=source_meta,
        branch_facts=b_facts,
        branch_facts_availability=b_avail,
        branch_facts_reason=b_reason,
        call_dependencies=c_deps,
        call_dependencies_availability=c_avail,
        call_dependencies_reason=c_reason,
        variable_dependencies=v_deps,
        variable_dependencies_availability=v_avail,
        variable_dependencies_reason=v_reason,
        type_dependencies=t_deps,
        type_dependencies_availability=t_avail,
        type_dependencies_reason=t_reason,
    )


def enrich_unit_metadata(
    functions: List[object],
    cursors_by_key: Dict[Tuple[str, int], ci.Cursor],
    project_files: Optional[Set[str]] = None,
    *,
    tu: Optional[ci.TranslationUnit] = None,
    main_file: str = "",
    macro_inst: Optional[Dict[Tuple[str, int], str]] = None,
    macro_def_file: Optional[Dict[str, Optional[str]]] = None,
    metadata_targets=None,
) -> None:
    """Populate ``RawFunction.metadata`` in a read-only post-pass after complexity analysis."""
    # Keep the complete function inventory for dependency resolution, even when
    # only a subset is enriched. None means the original full-metadata behavior.
    targets = functions if metadata_targets is None else [
        fn for fn in functions if (fn.file, fn.language, fn.signature) in metadata_targets
    ]
    if not targets:
        return
    sha_cache: Dict[str, Tuple[Optional[str], MetadataAvailability, Optional[str], bytes]] = {}
    callee_cache: Dict[int, tuple] = {}
    var_decl_cache: Dict[int, VariableDeclarationInfo] = {}
    type_cache: Dict[Tuple[str, str], dict] = {}
    project_defined_usrs: Set[str] = {fn.usr for fn in functions if getattr(fn, "usr", "")}
    macro_def_ranges: Dict[str, SourceRangeInfo] = {}
    macro_inv_ranges: Dict[Tuple[str, int], Tuple[int, int]] = {}
    if tu is not None:
        K = ci.CursorKind
        for ch in tu.cursor.get_children():
            ck = ch.kind
            if ck == K.MACRO_DEFINITION:
                rng = _make_any_file_range(ch.extent)
                if rng is not None and ch.spelling:
                    macro_def_ranges[ch.spelling] = rng
            elif ck == K.MACRO_INSTANTIATION:
                sf, _, _, so = _loc_parts(ch.extent.start)
                ef, _, _, eo = _loc_parts(ch.extent.end)
                if sf and sf == ef:
                    macro_inv_ranges[(sf, so)] = (so, eo)

    for fn in targets:
        key = (fn.file, fn.start_offset)
        cursor = cursors_by_key.get(key)
        if cursor is None:
            continue
        fn.metadata = collect_function_metadata(
            cursor,
            kind=fn.kind,
            file_path=fn.file,
            existing_usr=fn.usr,
            existing_return_type=fn.return_type,
            sha256_cache=sha_cache,
            project_files=project_files,
            main_file=main_file,
            project_defined_usrs=project_defined_usrs,
            macro_inst=macro_inst,
            macro_def_file=macro_def_file,
            macro_def_ranges=macro_def_ranges,
            macro_inv_ranges=macro_inv_ranges,
            callee_cache=callee_cache,
            var_decl_cache=var_decl_cache,
            type_cache=type_cache,
            is_cpp=(getattr(fn, "language", "C++") == "C++"),
        )
