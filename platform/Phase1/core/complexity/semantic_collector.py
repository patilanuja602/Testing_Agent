"""Stage 3B read-only semantic collectors for AST branch/condition facts and function-call dependencies.

Runs strictly as a single-pass read-only traversal over an already-parsed libclang
TranslationUnit. Does NOT touch ``_Counter``, ``_walk()``, decision counting,
token reconciliation, macro attribution, diagnostics, or build-configuration exploration.
"""
from __future__ import annotations

import ctypes
import os
from typing import Dict, List, Optional, Set, Tuple

import clang.cindex as ci

from models.analysis_result import (
    AllocationExpressionInfo,
    BranchConditionFact,
    CallDispatchKind,
    CallOperationKind,
    CallResolutionKind,
    CallResolutionStatus,
    CallTargetInfo,
    CallTargetScope,
    CaseRangeInfo,
    CcnContributionStatus,
    ConditionSourceInfo,
    DefinitionPresence,
    FunctionCallDependency,
    MacroProvenanceInfo,
    MetadataAvailability,
    SourceOriginKind,
    SourceRangeInfo,
    TypeDependency,
    TypeReferenceInfo,
    VariableDeclarationInfo,
    VariableDependency,
    VariableReferenceInfo,
    VariableScopeKind,
    VariableUsageKind,
)

_OP_LAND, _OP_LOR, _OP_ASSIGN = 20, 21, 22

_NESTED_STOP_KINDS = {
    ci.CursorKind.LAMBDA_EXPR,
    ci.CursorKind.FUNCTION_DECL,
    ci.CursorKind.CXX_METHOD,
    ci.CursorKind.CONSTRUCTOR,
    ci.CursorKind.DESTRUCTOR,
    ci.CursorKind.CONVERSION_FUNCTION,
    ci.CursorKind.FUNCTION_TEMPLATE,
    ci.CursorKind.CLASS_DECL,
    ci.CursorKind.STRUCT_DECL,
    ci.CursorKind.UNION_DECL,
    ci.CursorKind.CLASS_TEMPLATE,
}

_COMPILE_TIME_SKIP_KINDS = {
    k for k in (
        getattr(ci.CursorKind, name, None)
        for name in ("STATIC_ASSERT", "CXX_TYPEID_EXPR", "CXX_NOEXCEPT_EXPR")
    ) if k is not None
}

_BRANCH_NODE_KINDS = {
    ci.CursorKind.IF_STMT,
    ci.CursorKind.FOR_STMT,
    ci.CursorKind.CXX_FOR_RANGE_STMT,
    ci.CursorKind.WHILE_STMT,
    ci.CursorKind.DO_STMT,
    ci.CursorKind.SWITCH_STMT,
    ci.CursorKind.CASE_STMT,
    ci.CursorKind.DEFAULT_STMT,
    ci.CursorKind.CXX_CATCH_STMT,
    ci.CursorKind.CONDITIONAL_OPERATOR,
    ci.CursorKind.BINARY_OPERATOR,
}

_CALL_KINDS = {
    k for k in (
        getattr(ci.CursorKind, name, None)
        for name in ("CALL_EXPR", "CXX_NEW_EXPR", "CXX_DELETE_EXPR")
    ) if k is not None
}

_CTYPES_CONFIGURED = False


def _ensure_loc_ctypes() -> None:
    global _CTYPES_CONFIGURED
    if _CTYPES_CONFIGURED:
        return
    lib = ci.conf.lib
    lib.clang_getSpellingLocation.argtypes = [
        ci.SourceLocation,
        ctypes.POINTER(ci.c_object_p),
        ctypes.POINTER(ctypes.c_uint),
        ctypes.POINTER(ctypes.c_uint),
        ctypes.POINTER(ctypes.c_uint),
    ]
    lib.clang_getSpellingLocation.restype = None
    lib.clang_getExpansionLocation.argtypes = [
        ci.SourceLocation,
        ctypes.POINTER(ci.c_object_p),
        ctypes.POINTER(ctypes.c_uint),
        ctypes.POINTER(ctypes.c_uint),
        ctypes.POINTER(ctypes.c_uint),
    ]
    lib.clang_getExpansionLocation.restype = None
    _CTYPES_CONFIGURED = True


def _real(path: Optional[str]) -> str:
    # Lazy import avoids a module initialization cycle. The backend cache is
    # parse-scoped and released even on exceptions, unlike a process global.
    from core.complexity.clang_backend import _real as resolve
    return resolve(path)


def _loc_parts(loc: ci.SourceLocation) -> Tuple[str, int, int, int]:
    """Extract (real_file, line, col, offset) in ONE ctypes call."""
    f, line, col, off = loc._get_instantiation()
    return (_real(f.name) if f else "", line, col, off)


def _loc_via(fn, loc: ci.SourceLocation) -> Tuple[str, int, int, int]:
    _ensure_loc_ctypes()
    f = ci.c_object_p()
    line = ctypes.c_uint()
    col = ctypes.c_uint()
    off = ctypes.c_uint()
    fn(loc, ctypes.byref(f), ctypes.byref(line), ctypes.byref(col), ctypes.byref(off))
    fname = _real(ci.File(f).name) if f else ""
    return fname, line.value, col.value, off.value


def _make_range(ext: ci.SourceRange, expected_file: str, file_len: int) -> SourceRangeInfo:
    sf, sl, sc, so = _loc_parts(ext.start)
    ef, el, ec, eo = _loc_parts(ext.end)
    if not sf or not ef or sf != expected_file or ef != expected_file:
        return SourceRangeInfo(
            availability=MetadataAvailability.UNAVAILABLE,
            reason="Source range spans macro-expanded or external file locations",
        )
    if so < 0 or eo < so or eo > file_len:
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
        start_offset=so,
        end_offset=eo,
        availability=MetadataAvailability.AVAILABLE,
    )


def _make_any_file_range(ext: ci.SourceRange) -> Optional[SourceRangeInfo]:
    sf, sl, sc, so = _loc_parts(ext.start)
    ef, el, ec, eo = _loc_parts(ext.end)
    if not sf or not ef or sf != ef or so < 0 or eo < so:
        return None
    return SourceRangeInfo(
        file=sf,
        start_line=sl,
        end_line=el,
        start_col=sc,
        end_col=ec,
        start_offset=so,
        end_offset=eo,
        availability=MetadataAvailability.AVAILABLE,
    )


def _slice_range(rng: SourceRangeInfo, file_bytes: bytes) -> Optional[str]:
    if rng.availability is not MetadataAvailability.AVAILABLE:
        return None
    if rng.start_offset is None or rng.end_offset is None:
        return None
    return file_bytes[rng.start_offset:rng.end_offset].decode("utf-8", errors="replace").strip()


def _function_roots(cursor: ci.Cursor) -> List[ci.Cursor]:
    """Executable AST roots owned directly by ``cursor`` (body + ctor initializers + default args)."""
    K = ci.CursorKind
    roots: List[ci.Cursor] = []
    body_offset: Optional[int] = None
    for ch in cursor.get_children():
        ck = ch.kind
        if ck in (K.COMPOUND_STMT, K.CXX_TRY_STMT):
            body_offset = ch.extent.start.offset
            roots.append(ch)
        elif ck == K.PARM_DECL:
            for sub in ch.get_children():
                if sub.kind.is_expression() and sub.kind not in _NESTED_STOP_KINDS:
                    roots.append(sub)
        elif cursor.kind == K.CONSTRUCTOR and ck.is_expression():
            if body_offset is None or ch.extent.start.offset < body_offset:
                roots.append(ch)
    return roots


def _eval_int(node: ci.Cursor) -> Optional[int]:
    try:
        res = ci.conf.lib.clang_Cursor_Evaluate(node)
    except Exception:  # noqa: BLE001
        return None
    if not res:
        return None
    try:
        if ci.conf.lib.clang_EvalResult_getKind(res) == 1:
            return int(ci.conf.lib.clang_EvalResult_getAsLongLong(res))
        return None
    finally:
        ci.conf.lib.clang_EvalResult_dispose(res)


def _is_if_constexpr(rng: SourceRangeInfo, file_bytes: bytes) -> bool:
    text = _slice_range(rng, file_bytes) or ""
    head = " ".join(text[:40].split())
    return head.startswith("if constexpr") or head.startswith("if consteval")


def _qualified_decl_name(c: ci.Cursor) -> str:
    parts: List[str] = []
    cur = c
    while cur is not None and cur.kind != ci.CursorKind.TRANSLATION_UNIT:
        if cur.spelling:
            parts.append(cur.spelling)
        cur = cur.semantic_parent
    return "::".join(reversed(parts)) if parts else (c.spelling or "")


def collect_branches_and_calls(
    cursor: ci.Cursor,
    expected_file: str,
    file_bytes: bytes,
    *,
    main_file: str = "",
    project_files: Optional[Set[str]] = None,
    project_defined_usrs: Optional[Set[str]] = None,
    macro_inst: Optional[Dict[Tuple[str, int], str]] = None,
    macro_def_file: Optional[Dict[str, Optional[str]]] = None,
    macro_def_ranges: Optional[Dict[str, SourceRangeInfo]] = None,
    macro_inv_ranges: Optional[Dict[Tuple[str, int], Tuple[int, int]]] = None,
    callee_cache: Optional[Dict[int, tuple]] = None,
    var_decl_cache: Optional[Dict[int, VariableDeclarationInfo]] = None,
    type_cache: Optional[Dict[Tuple[str, str], dict]] = None,
    is_cpp: bool = True,
) -> Tuple[
    List[BranchConditionFact],
    MetadataAvailability,
    Optional[str],
    List[FunctionCallDependency],
    MetadataAvailability,
    Optional[str],
    List[VariableDependency],
    MetadataAvailability,
    Optional[str],
    List[TypeDependency],
    MetadataAvailability,
    Optional[str],
]:
    """Single-pass read-only collector for both branch/condition facts and call dependencies."""
    K = ci.CursorKind
    lib = ci.conf.lib
    pfiles = project_files or set()
    p_usrs = project_defined_usrs or set()
    m_inst = macro_inst or {}
    m_def_file = macro_def_file or {}
    m_def_rng = macro_def_ranges or {}
    m_inv_rng = macro_inv_ranges or {}

    base_origin = (
        SourceOriginKind.MAIN_SOURCE
        if (main_file and expected_file == main_file)
        else SourceOriginKind.PROJECT_HEADER
    )

    facts: List[BranchConditionFact] = []
    children_map: Dict[str, List[str]] = {}
    br_counter = [0]

    calls: List[FunctionCallDependency] = []
    call_counter = [0]

    vars_order: List[int] = []
    vars_decls: Dict[int, VariableDeclarationInfo] = {}
    vars_refs: Dict[int, List[VariableReferenceInfo]] = {}
    var_counter = [0]

    types_order: List[Tuple[str, str]] = []
    types_meta: Dict[Tuple[str, str], dict] = {}
    types_refs: Dict[Tuple[str, str], List[TypeReferenceInfo]] = {}
    type_counter = [0]

    _ARRAY_KINDS = {
        ci.TypeKind.CONSTANTARRAY,
        ci.TypeKind.INCOMPLETEARRAY,
        ci.TypeKind.VARIABLEARRAY,
        ci.TypeKind.DEPENDENTSIZEDARRAY,
    }
    _GLOBAL_PARENTS = {K.TRANSLATION_UNIT, K.NAMESPACE}
    _RECORD_DECL_KINDS = {K.STRUCT_DECL, K.CLASS_DECL, K.UNION_DECL, K.ENUM_DECL, K.CLASS_TEMPLATE}

    def _var_ownership(decl_cursor: ci.Cursor) -> CallTargetScope:
        loc = decl_cursor.location
        if loc.file and lib.clang_Location_isInSystemHeader(loc):
            return CallTargetScope.SYSTEM
        df = _real(loc.file.name) if loc.file else ""
        if df and df in pfiles:
            return CallTargetScope.PROJECT
        if df:
            return CallTargetScope.THIRD_PARTY
        return CallTargetScope.UNKNOWN

    def _build_var_decl(decl_cursor: ci.Cursor) -> VariableDeclarationInfo:
        dh = decl_cursor.hash
        if var_decl_cache is not None and dh in var_decl_cache:
            return var_decl_cache[dh]
        dk = decl_cursor.kind
        t = decl_cursor.type
        ct = t.get_canonical() if t is not None and t.kind != ci.TypeKind.INVALID else None
        tk = t.kind if t is not None else ci.TypeKind.INVALID
        ck = ct.kind if ct is not None else tk
        sc = getattr(decl_cursor, "storage_class", None)
        sc_name = sc.name if sc is not None else None
        if dk == K.PARM_DECL:
            scope = VariableScopeKind.PARAMETER
        elif dk == K.FIELD_DECL:
            scope = VariableScopeKind.MEMBER
        elif dk == K.VAR_DECL:
            sp = decl_cursor.semantic_parent
            is_glob = sp is not None and sp.kind in _GLOBAL_PARENTS
            is_static = sc_name == "STATIC"
            if is_glob:
                scope = VariableScopeKind.STATIC_GLOBAL if is_static else VariableScopeKind.GLOBAL
            else:
                scope = VariableScopeKind.STATIC_LOCAL if is_static else VariableScopeKind.LOCAL
        else:
            scope = VariableScopeKind.UNKNOWN
        t_decl = t.get_declaration() if t is not None and tk != ci.TypeKind.INVALID else None
        is_td = tk == ci.TypeKind.TYPEDEF or (
            tk == ci.TypeKind.ELABORATED and t_decl is not None
            and t_decl.kind in (K.TYPEDEF_DECL, K.TYPE_ALIAS_DECL)
        )
        t_spell = t.spelling if t is not None else ""
        is_auto = (tk == ci.TypeKind.AUTO) or (t_spell == "auto" or t_spell.startswith("auto "))
        info = VariableDeclarationInfo(
            name=decl_cursor.spelling or "",
            usr=decl_cursor.get_usr() or None,
            decl_kind=dk.name,
            type_spelling=t_spell,
            canonical_type=ct.spelling if ct is not None else None,
            scope=scope,
            storage_class=sc_name,
            is_array=(tk in _ARRAY_KINDS or ck in _ARRAY_KINDS),
            is_pointer=(tk in (ci.TypeKind.POINTER, ci.TypeKind.MEMBERPOINTER) or ck in (ci.TypeKind.POINTER, ci.TypeKind.MEMBERPOINTER)),
            is_reference=(tk in (ci.TypeKind.LVALUEREFERENCE, ci.TypeKind.RVALUEREFERENCE) or ck in (ci.TypeKind.LVALUEREFERENCE, ci.TypeKind.RVALUEREFERENCE)),
            is_typedef=is_td,
            is_auto=is_auto,
            ownership=_var_ownership(decl_cursor),
            declaration_range=_make_any_file_range(decl_cursor.extent),
        )
        if var_decl_cache is not None:
            var_decl_cache[dh] = info
        return info

    def _record_var_ref(decl_cursor: ci.Cursor, usage: VariableUsageKind, in_cond: bool, rng: Optional[SourceRangeInfo], is_macro: bool = False) -> None:
        dh = decl_cursor.hash
        if dh not in vars_decls:
            vars_order.append(dh)
            vars_decls[dh] = _build_var_decl(decl_cursor)
            vars_refs[dh] = []
        vars_refs[dh].append(VariableReferenceInfo(
            usage_kind=usage,
            used_in_condition=in_cond,
            source_range=rng,
            is_macro_expanded=is_macro,
        ))

    def _build_type_meta(t: ci.Type) -> dict:
        ct = t.get_canonical()
        t_spell = t.spelling or ""
        c_spell = ct.spelling if ct is not None and ct.kind != ci.TypeKind.INVALID else None
        key = (t_spell, c_spell or "")
        if type_cache is not None and key in type_cache:
            return type_cache[key]

        tk = t.kind
        ck = ct.kind if ct is not None else tk
        ref_kind: Optional[str] = None
        if tk == ci.TypeKind.LVALUEREFERENCE or ck == ci.TypeKind.LVALUEREFERENCE:
            ref_kind = "lvalue"
        elif tk == ci.TypeKind.RVALUEREFERENCE or ck == ci.TypeKind.RVALUEREFERENCE:
            ref_kind = "rvalue"

        ptr_depth = 0
        cur_t = t
        while cur_t is not None and cur_t.kind in (ci.TypeKind.POINTER, ci.TypeKind.BLOCKPOINTER, ci.TypeKind.MEMBERPOINTER):
            ptr_depth += 1
            cur_t = cur_t.get_pointee()

        is_arr = tk in _ARRAY_KINDS or ck in _ARRAY_KINDS
        arr_size: Optional[int] = None
        if tk == ci.TypeKind.CONSTANTARRAY:
            try:
                sz = t.get_array_size()
                if sz >= 0:
                    arr_size = sz
            except Exception:  # noqa: BLE001
                pass

        # Unwrap pointer/ref to inspect underlying declaration
        base_t = t
        for _ in range(8):
            if base_t.kind in (ci.TypeKind.POINTER, ci.TypeKind.LVALUEREFERENCE, ci.TypeKind.RVALUEREFERENCE):
                pt = base_t.get_pointee()
                if pt is None or pt.kind == ci.TypeKind.INVALID:
                    break
                base_t = pt
            elif base_t.kind in _ARRAY_KINDS:
                et = base_t.get_array_element_type()
                if et is None or et.kind == ci.TypeKind.INVALID:
                    break
                base_t = et
            else:
                break

        decl = base_t.get_declaration()
        has_decl = decl is not None and decl.kind != K.NO_DECL_FOUND
        decl_name = decl.spelling or None if has_decl else None
        decl_usr = decl.get_usr() or None if has_decl else None
        decl_rng = _make_any_file_range(decl.extent) if has_decl else None
        ownership = _var_ownership(decl) if has_decl else CallTargetScope.UNKNOWN

        is_td = has_decl and decl.kind in (K.TYPEDEF_DECL, K.TYPE_ALIAS_DECL)
        underlying: Optional[str] = None
        if is_td:
            try:
                ut = decl.underlying_typedef_type
                if ut is not None and ut.kind != ci.TypeKind.INVALID:
                    underlying = ut.spelling
            except Exception:  # noqa: BLE001
                pass

        is_incomplete = bool(has_decl and decl.kind in _RECORD_DECL_KINDS and not decl.is_definition())
        base_classes: List[str] = []
        if has_decl and decl.kind in (K.STRUCT_DECL, K.CLASS_DECL):
            for ch in decl.get_children():
                if ch.kind == K.CXX_BASE_SPECIFIER:
                    base_classes.append(ch.type.spelling or ch.spelling or "")

        t_args: List[str] = []
        try:
            n_args = base_t.get_num_template_arguments()
            if n_args > 0:
                for i in range(n_args):
                    at = base_t.get_template_argument_type(i)
                    if at is not None and at.kind != ci.TypeKind.INVALID:
                        t_args.append(at.spelling)
        except Exception:  # noqa: BLE001
            pass

        if is_incomplete:
            cat = "incomplete"
        elif is_td:
            cat = "typedef"
        elif ptr_depth > 0:
            if cur_t is not None and cur_t.get_canonical().kind in (ci.TypeKind.FUNCTIONPROTO, ci.TypeKind.FUNCTIONNOPROTO):
                cat = "function_pointer"
            else:
                cat = "pointer"
        elif ref_kind == "lvalue":
            cat = "lvalue_reference"
        elif ref_kind == "rvalue":
            cat = "rvalue_reference"
        elif is_arr:
            cat = "array"
        elif has_decl and decl.kind == K.UNION_DECL:
            cat = "union"
        elif has_decl and decl.kind == K.ENUM_DECL:
            cat = "enum"
        elif has_decl and decl.kind in (K.STRUCT_DECL, K.CLASS_DECL, K.CLASS_TEMPLATE):
            cat = "template_type" if t_args else "record"
        elif ck == ci.TypeKind.VOID:
            cat = "void"
        elif ck == ci.TypeKind.UNEXPOSED:
            cat = "template_type"
        else:
            cat = "builtin" if ck.value <= ci.TypeKind.NULLPTR.value else ck.name.lower()

        meta = {
            "type_spelling": t_spell,
            "canonical_type": c_spell,
            "type_category": cat,
            "decl_name": decl_name,
            "decl_usr": decl_usr,
            "is_typedef": is_td,
            "underlying_type": underlying,
            "pointer_depth": ptr_depth,
            "reference_kind": ref_kind,
            "is_const": bool(t.is_const_qualified()),
            "is_volatile": bool(t.is_volatile_qualified()),
            "is_restrict": bool(t.is_restrict_qualified()),
            "is_array": is_arr,
            "array_size": arr_size,
            "template_arguments": t_args,
            "base_classes": base_classes,
            "is_incomplete": is_incomplete,
            "declaration_range": decl_rng,
            "ownership": ownership,
        }
        if type_cache is not None:
            type_cache[key] = meta
        return meta

    def _record_type(t: Optional[ci.Type], context_kind: str, ref_rng: Optional[SourceRangeInfo]) -> None:
        if t is None or t.kind == ci.TypeKind.INVALID or not t.spelling:
            return
        ct = t.get_canonical()
        key = (t.spelling, ct.spelling if ct is not None and ct.kind != ci.TypeKind.INVALID else "")
        if key not in types_meta:
            types_order.append(key)
            types_meta[key] = _build_type_meta(t)
            types_refs[key] = []
        types_refs[key].append(TypeReferenceInfo(context_kind=context_kind, source_range=ref_rng))

    def next_br_id() -> str:
        br_counter[0] += 1
        return f"br-{br_counter[0]:04d}"

    def next_call_id() -> str:
        call_counter[0] += 1
        return f"call-{call_counter[0]:04d}"

    def add_fact(fact: BranchConditionFact) -> str:
        facts.append(fact)
        children_map.setdefault(fact.fact_id, [])
        if fact.parent_fact_id is not None:
            children_map.setdefault(fact.parent_fact_id, []).append(fact.fact_id)
        return fact.fact_id

    def _macro_origin(macro_name: str) -> SourceOriginKind:
        def_f = m_def_file.get(macro_name)
        if def_f is None:
            if macro_name.startswith("__"):
                return SourceOriginKind.COMPILER_BUILTIN
            return SourceOriginKind.COMMAND_LINE_MACRO
        if def_f in pfiles:
            return SourceOriginKind.PROJECT_MACRO
        return SourceOriginKind.SYSTEM_HEADER_MACRO

    def _node_provenance(node: ci.Cursor, rng: Optional[SourceRangeInfo] = None) -> Tuple[SourceOriginKind, Optional[MacroProvenanceInfo]]:
        if not m_inst:
            return base_origin, None
        if rng is not None and rng.availability is MetadataAvailability.AVAILABLE and rng.start_offset is not None:
            exp_f, exp_l, exp_c, exp_o = expected_file, rng.start_line or 0, rng.start_col or 0, rng.start_offset
        else:
            exp_f, exp_l, exp_c, exp_o = _loc_via(lib.clang_getExpansionLocation, node.location)
        mname = m_inst.get((exp_f, exp_o))
        if mname is None and m_inv_rng:
            for (mf, mo), (ms, me) in m_inv_rng.items():
                if mf == exp_f and ms <= exp_o < me:
                    mname = m_inst.get((mf, mo))
                    if mname:
                        exp_o = mo
                        break
        if mname is None:
            return base_origin, None

        orig = _macro_origin(mname)
        spl_f, spl_l, spl_c, spl_o = _loc_via(lib.clang_getSpellingLocation, node.location)
        inv_span = m_inv_rng.get((exp_f, exp_o))
        exp_rng = (
            SourceRangeInfo(
                file=exp_f, start_line=exp_l, end_line=exp_l,
                start_col=exp_c, end_col=exp_c,
                start_offset=inv_span[0] if inv_span else exp_o,
                end_offset=inv_span[1] if inv_span else exp_o,
                availability=MetadataAvailability.AVAILABLE,
            )
            if exp_f == expected_file else None
        )
        spl_rng = (
            SourceRangeInfo(
                file=spl_f, start_line=spl_l, end_line=spl_l,
                start_col=spl_c, end_col=spl_c,
                start_offset=spl_o, end_offset=spl_o,
                availability=MetadataAvailability.AVAILABLE,
            )
            if spl_f else None
        )
        in_arg = bool(inv_span and spl_f == exp_f and inv_span[0] <= spl_o < inv_span[1])
        return orig, MacroProvenanceInfo(
            is_macro_expanded=True,
            macro_name=mname,
            origin=orig,
            spelling_range=spl_rng,
            expansion_range=exp_rng,
            macro_definition_range=m_def_rng.get(mname),
            condition_in_macro_body=not in_arg,
            condition_in_macro_argument=in_arg,
        )

    def _cond_info(
        cond_node: Optional[ci.Cursor],
        fallback_reason: str = "Condition expression not exposed by AST",
        parent_macro: Optional[MacroProvenanceInfo] = None,
        parent_origin: Optional[SourceOriginKind] = None,
        known_rng: Optional[SourceRangeInfo] = None,
    ) -> ConditionSourceInfo:
        if cond_node is None:
            return ConditionSourceInfo(
                origin=parent_origin or base_origin,
                availability=MetadataAvailability.UNAVAILABLE,
                reason=fallback_reason,
            )
        rng = known_rng if known_rng is not None else _make_range(cond_node.extent, expected_file, len(file_bytes))
        c_orig, c_prov = _node_provenance(cond_node, rng)
        if c_prov is None and parent_macro is not None:
            c_prov = parent_macro
            c_orig = parent_origin or parent_macro.origin

        if rng.availability is not MetadataAvailability.AVAILABLE:
            return ConditionSourceInfo(
                source_range=rng,
                is_macro_expanded=True,
                origin=c_orig,
                macro_provenance=c_prov,
                availability=MetadataAvailability.UNAVAILABLE,
                reason=rng.reason,
            )

        # Empty byte span or macro-internal node
        if rng.start_offset == rng.end_offset:
            return ConditionSourceInfo(
                text=None,
                source_range=rng,
                is_macro_expanded=True,
                origin=c_orig,
                macro_provenance=c_prov,
                availability=MetadataAvailability.PARTIAL if c_prov else MetadataAvailability.UNAVAILABLE,
                reason="Condition tokens originate inside a macro expansion; exact condition slice is unavailable",
            )

        text = _slice_range(rng, file_bytes)
        if not text:
            return ConditionSourceInfo(
                text=None,
                source_range=rng,
                is_macro_expanded=bool(c_prov),
                origin=c_orig,
                macro_provenance=c_prov,
                availability=MetadataAvailability.UNAVAILABLE,
                reason="Condition slice produced empty text",
            )

        if c_prov is not None:
            # Check if the condition spelling is in the macro argument vs macro body
            spl_f, spl_l, spl_c, spl_o = _loc_via(lib.clang_getSpellingLocation, cond_node.location)
            inv_span = m_inv_rng.get((expected_file, c_prov.expansion_range.start_offset)) if c_prov.expansion_range and c_prov.expansion_range.start_offset is not None else None
            in_arg = bool(inv_span and spl_f == expected_file and inv_span[0] <= spl_o < inv_span[1])
            arg_text = text if in_arg else None
            c_prov = MacroProvenanceInfo(
                is_macro_expanded=True,
                macro_name=c_prov.macro_name,
                origin=c_orig,
                spelling_range=c_prov.spelling_range,
                expansion_range=c_prov.expansion_range,
                macro_definition_range=c_prov.macro_definition_range,
                condition_in_macro_body=not in_arg,
                condition_in_macro_argument=in_arg,
                argument_range=rng if in_arg else None,
                argument_text=arg_text,
            )
            return ConditionSourceInfo(
                text=text,
                source_range=rng,
                is_macro_expanded=True,
                origin=c_orig,
                macro_provenance=c_prov,
                availability=MetadataAvailability.PARTIAL,
                reason=f"Condition involves macro '{c_prov.macro_name}' ({'argument' if in_arg else 'macro body'})",
            )

        return ConditionSourceInfo(
            text=text,
            source_range=rng,
            is_macro_expanded=False,
            origin=c_orig,
            availability=MetadataAvailability.AVAILABLE,
        )

    def _ccn_fields(origin: SourceOriginKind, in_ct: bool, *, convention_excluded: bool = False,
                    excl_reason: Optional[str] = None) -> Tuple[CcnContributionStatus, bool, bool, Optional[str]]:
        if convention_excluded:
            return CcnContributionStatus.EXCLUDED_BY_EXISTING_CONVENTION, False, True, excl_reason
        if origin is SourceOriginKind.SYSTEM_HEADER_MACRO:
            return (
                CcnContributionStatus.EXCLUDED_BY_EXISTING_CONVENTION,
                False,
                True,
                "Expanded inside a system-header macro (excluded by existing CCN convention)",
            )
        if in_ct:
            return (
                CcnContributionStatus.EXCLUDED_BY_EXISTING_CONVENTION,
                False,
                True,
                "Inside compile-time context",
            )
        return CcnContributionStatus.COUNTED, True, False, None

    def _record_call(node: ci.Cursor, k: ci.CursorKind, *, skip_ctor_child: bool = False) -> bool:
        """Record a call or allocation/deallocation expression. Returns True if child CONSTRUCTOR CALL_EXPR should be skipped."""
        rng = _make_range(node.extent, expected_file, len(file_bytes))
        try:
            arg_count = len(list(node.get_arguments()))
        except Exception:  # noqa: BLE001
            arg_count = 0

        if k in (K.CXX_NEW_EXPR, K.CXX_DELETE_EXPR):
            is_alloc = k == K.CXX_NEW_EXPR
            op_kind = CallOperationKind.ALLOCATION_EXPRESSION if is_alloc else CallOperationKind.DEALLOCATION_EXPRESSION
            text = _slice_range(rng, file_bytes) or ("new" if is_alloc else "delete")
            is_array = ("[" in text and "]" in text and (text.lstrip().startswith("delete[]") or text.lstrip().startswith("delete [") or ("[" in text and is_alloc)))
            is_placement = is_alloc and text.lstrip().startswith("new (") or text.lstrip().startswith("new(")
            alloc_type: Optional[str] = None
            if is_alloc:
                ts = node.type.spelling or ""
                alloc_type = ts[:-1].strip() if ts.endswith("*") else ts
            else:
                for g in node.get_children():
                    if g.kind.is_expression():
                        pt = g.type.get_pointee()
                        if pt is not None and pt.kind != ci.TypeKind.INVALID:
                            alloc_type = pt.spelling
                        break

            ctor_name = ctor_usr = None
            ctor_avail: Optional[bool] = None
            skipped_child = False
            if is_alloc:
                for g in node.get_children():
                    if g.kind == K.CALL_EXPR and g.referenced is not None and g.referenced.kind == K.CONSTRUCTOR:
                        ctor_name = _qualified_decl_name(g.referenced)
                        ctor_usr = g.referenced.get_usr() or None
                        ctor_avail = True
                        skipped_child = True
                        break

            ref = node.referenced
            sel_op_name = sel_op_usr = None
            scope = CallTargetScope.BUILTIN
            def_pres = DefinitionPresence.NOT_APPLICABLE
            dispatch = CallDispatchKind.NOT_APPLICABLE
            legacy_cls = CallResolutionKind.EXTERNAL
            if ref is not None:
                sel_op_name = ref.spelling or None
                sel_op_usr = ref.get_usr() or None
                ref_f = _real(ref.location.file.name) if ref.location.file else ""
                if ref_f in pfiles:
                    scope = CallTargetScope.PROJECT
                    legacy_cls = CallResolutionKind.DIRECT
                    def_pres = DefinitionPresence.DEFINITION_IN_TRANSLATION_UNIT if ref.get_definition() else DefinitionPresence.NOT_FOUND_IN_ANALYZED_INPUTS
                elif ref.location.file and ci.conf.lib.clang_Location_isInSystemHeader(ref.location):
                    scope = CallTargetScope.SYSTEM
                    def_pres = DefinitionPresence.DECLARATION_ONLY_OUTSIDE_ANALYZED_INPUTS
                dispatch = CallDispatchKind.DIRECT

            alloc_info = AllocationExpressionInfo(
                is_allocation=is_alloc,
                is_array=is_array,
                allocated_type=alloc_type,
                is_placement=is_placement,
                selected_operator_name=sel_op_name,
                selected_operator_usr=sel_op_usr,
                associated_constructor_name=ctor_name,
                associated_constructor_usr=ctor_usr,
                constructor_available=ctor_avail,
            )
            calls.append(FunctionCallDependency(
                call_id=next_call_id(),
                call_expr_kind=k.name,
                operation_kind=op_kind,
                dispatch_kind=dispatch,
                call_resolution_status=CallResolutionStatus.RESOLVED,
                target_scope=scope,
                definition_presence=def_pres,
                classification=legacy_cls,
                target=CallTargetInfo(
                    callee_name=sel_op_name or ("new" if is_alloc else "delete"),
                    qualified_name=sel_op_name or ("operator new" if is_alloc else "operator delete"),
                    callee_usr=sel_op_usr,
                    referenced_kind=ref.kind.name if ref is not None else None,
                    is_operator_call=True,
                    is_external=(scope in (CallTargetScope.BUILTIN, CallTargetScope.SYSTEM, CallTargetScope.THIRD_PARTY)),
                ),
                allocation_info=alloc_info,
                argument_count=arg_count,
                source_range=rng,
                resolution_status=MetadataAvailability.AVAILABLE,
                reason=None if sel_op_name else "Built-in C++ allocation/deallocation expression",
            ))
            return skipped_child

        # Regular CALL_EXPR
        ref = node.referenced
        is_implicit_or_unresolved = (
            ref is None
            or ref.kind == K.OVERLOADED_DECL_REF
            or (ref.kind == K.FUNCTION_DECL and (
                ref.location.file is None or _loc_parts(ref.extent.start)[3] == _loc_parts(ref.extent.end)[3]
            ))
        )
        if is_implicit_or_unresolved:
            text = _slice_range(rng, file_bytes) or node.spelling or ""
            callee_name = (ref.spelling if ref is not None and ref.spelling else None) or node.spelling or text.split("(")[0].strip()
            calls.append(FunctionCallDependency(
                call_id=next_call_id(),
                call_expr_kind=k.name,
                operation_kind=CallOperationKind.FUNCTION_CALL,
                dispatch_kind=CallDispatchKind.UNKNOWN,
                call_resolution_status=CallResolutionStatus.UNRESOLVED,
                target_scope=CallTargetScope.UNKNOWN,
                definition_presence=DefinitionPresence.UNKNOWN,
                classification=CallResolutionKind.UNRESOLVED,
                target=CallTargetInfo(
                    callee_name=callee_name,
                    referenced_kind=ref.kind.name if ref is not None else None,
                ),
                argument_count=arg_count,
                source_range=rng,
                resolution_status=MetadataAvailability.UNAVAILABLE,
                reason="Callee declaration is implicit or unresolved in this translation unit",
            ))
            return False

        ref_hash = ref.hash
        cached = callee_cache.get(ref_hash) if callee_cache is not None else None
        if cached is not None:
            (
                op_kind, dispatch, res_stat, scope, def_pres,
                legacy_cls, target_info, avail, reason,
            ) = cached
            calls.append(FunctionCallDependency(
                call_id=next_call_id(),
                call_expr_kind=k.name,
                operation_kind=op_kind,
                dispatch_kind=dispatch,
                call_resolution_status=res_stat,
                target_scope=scope,
                definition_presence=def_pres,
                classification=legacy_cls,
                target=target_info,
                argument_count=arg_count,
                source_range=rng,
                resolution_status=avail,
                reason=reason,
            ))
            return False

        rk = ref.kind
        ref_usr = ref.get_usr() or None
        ref_name = ref.spelling or node.spelling or ""
        qual_name = _qualified_decl_name(ref)
        is_member = rk in (K.CXX_METHOD, K.CONSTRUCTOR, K.DESTRUCTOR, K.CONVERSION_FUNCTION)
        is_ctor = rk == K.CONSTRUCTOR
        is_op = ref_name.startswith("operator")
        is_virtual = bool(ref.is_virtual_method()) if rk == K.CXX_METHOD else False
        sem_parent = ref.semantic_parent
        is_lambda_call = bool(
            is_member and ref_name == "operator()" and sem_parent is not None and sem_parent.is_anonymous()
        )
        is_indirect_var = rk in (K.VAR_DECL, K.PARM_DECL, K.FIELD_DECL)

        op_kind = (
            CallOperationKind.CONSTRUCTOR_CALL if is_ctor
            else (CallOperationKind.OPERATOR_CALL if is_op else CallOperationKind.FUNCTION_CALL)
        )

        ref_file = _real(ref.location.file.name) if ref.location.file else ""
        in_sys = bool(lib.clang_Location_isInSystemHeader(ref.location)) if ref.location.file else False
        if in_sys:
            scope = CallTargetScope.SYSTEM
        elif ref_file and ref_file in pfiles:
            scope = CallTargetScope.PROJECT
        elif ref_file:
            scope = CallTargetScope.THIRD_PARTY
        else:
            scope = CallTargetScope.UNKNOWN

        decl_rng = _make_any_file_range(ref.extent)
        defn = None if is_indirect_var else ref.get_definition()
        defn_rng = _make_any_file_range(defn.extent) if defn is not None else None

        if is_indirect_var:
            def_pres = DefinitionPresence.NOT_APPLICABLE
            has_def = False
            def_reason = "Indirect call through pointer/reference variable"
        elif defn is not None:
            def_pres = DefinitionPresence.DEFINITION_IN_TRANSLATION_UNIT
            has_def = True
            def_reason = None
        elif ref_usr and ref_usr in p_usrs:
            def_pres = DefinitionPresence.DEFINITION_IN_ANALYZED_INPUTS
            has_def = True
            def_reason = None
        elif scope in (CallTargetScope.SYSTEM, CallTargetScope.THIRD_PARTY):
            def_pres = DefinitionPresence.DECLARATION_ONLY_OUTSIDE_ANALYZED_INPUTS
            has_def = False
            def_reason = "Declared outside analyzed inputs; definition not present in translation unit"
        elif scope is CallTargetScope.PROJECT:
            def_pres = DefinitionPresence.NOT_FOUND_IN_ANALYZED_INPUTS
            has_def = False
            def_reason = "Declared in project inputs, but no definition was found in analyzed files"
        else:
            def_pres = DefinitionPresence.UNKNOWN
            has_def = False
            def_reason = "Definition location could not be determined"

        if is_indirect_var:
            dispatch = CallDispatchKind.INDIRECT
            res_stat = CallResolutionStatus.PARTIAL
            avail = MetadataAvailability.PARTIAL
            reason = f"Indirect call through {rk.name.lower()} '{ref_name}'; runtime target is not statically known"
            legacy_cls = CallResolutionKind.INDIRECT
        elif is_virtual:
            dispatch = CallDispatchKind.VIRTUAL
            res_stat = CallResolutionStatus.PARTIAL
            avail = MetadataAvailability.PARTIAL
            reason = "Virtual method call; static declaration resolved, runtime target depends on dynamic dispatch"
            legacy_cls = CallResolutionKind.VIRTUAL_DISPATCH_POSSIBLE
        else:
            dispatch = CallDispatchKind.DIRECT
            res_stat = CallResolutionStatus.RESOLVED
            avail = MetadataAvailability.AVAILABLE
            reason = def_reason
            if scope in (CallTargetScope.SYSTEM, CallTargetScope.THIRD_PARTY) or def_pres in (
                DefinitionPresence.DECLARATION_ONLY_OUTSIDE_ANALYZED_INPUTS,
                DefinitionPresence.NOT_FOUND_IN_ANALYZED_INPUTS,
            ):
                legacy_cls = CallResolutionKind.EXTERNAL
            else:
                legacy_cls = CallResolutionKind.DIRECT

        target_info = CallTargetInfo(
            callee_name=ref_name,
            qualified_name=qual_name,
            callee_usr=ref_usr,
            referenced_kind=rk.name,
            declaration_range=decl_rng,
            definition_range=defn_rng,
            has_definition_observed=has_def,
            definition_reason=def_reason,
            is_member_call=is_member,
            is_constructor_call=is_ctor,
            is_operator_call=is_op,
            is_virtual_dispatch_possible=is_virtual,
            is_external=(scope in (CallTargetScope.SYSTEM, CallTargetScope.THIRD_PARTY)),
            is_lambda_call=is_lambda_call,
        )
        if callee_cache is not None:
            callee_cache[ref_hash] = (
                op_kind, dispatch, res_stat, scope, def_pres,
                legacy_cls, target_info, avail, reason,
            )
        calls.append(FunctionCallDependency(
            call_id=next_call_id(),
            call_expr_kind=k.name,
            operation_kind=op_kind,
            dispatch_kind=dispatch,
            call_resolution_status=res_stat,
            target_scope=scope,
            definition_presence=def_pres,
            classification=legacy_cls,
            target=target_info,
            argument_count=arg_count,
            source_range=rng,
            resolution_status=avail,
            reason=reason,
        ))
        return False

    def _unary_usage(node: ci.Cursor) -> Optional[VariableUsageKind]:
        rng = _make_range(node.extent, expected_file, len(file_bytes))
        if rng.availability is MetadataAvailability.AVAILABLE and rng.start_offset is not None and rng.end_offset is not None:
            text = file_bytes[rng.start_offset:min(rng.end_offset, rng.start_offset + 4)].decode("utf-8", errors="replace").lstrip()
            end_text = file_bytes[max(rng.start_offset, rng.end_offset - 2):rng.end_offset].decode("utf-8", errors="replace")
            if text.startswith(("++", "--")) or end_text.endswith(("++", "--")):
                return VariableUsageKind.READ_WRITE
            if text.startswith("&"):
                return VariableUsageKind.ADDRESS_TAKEN
            if text.startswith("*"):
                return VariableUsageKind.DEREFERENCE
        return None

    def _record_lambda_captures(lam_node: ci.Cursor) -> None:
        seen_cap: Set[int] = set()
        for ch in lam_node.get_children():
            ck = ch.kind
            in_body = ck == K.COMPOUND_STMT
            stack = [ch]
            while stack:
                cur = stack.pop()
                if cur.kind == K.DECL_REF_EXPR and cur.referenced is not None:
                    r = cur.referenced
                    if r.kind in (K.VAR_DECL, K.PARM_DECL, K.FIELD_DECL):
                        # Before body: explicit capture initializer; inside body: outer variable captured by ref/value
                        if (not in_body or r.hash in vars_decls) and r.hash not in seen_cap:
                            seen_cap.add(r.hash)
                            crng = _make_range(cur.extent, expected_file, len(file_bytes))
                            _record_var_ref(r, VariableUsageKind.LAMBDA_CAPTURE, False, crng, crng.availability is not MetadataAvailability.AVAILABLE)
                for sub in cur.get_children():
                    if sub.kind not in _NESTED_STOP_KINDS:
                        stack.append(sub)

    # Seed parameter types, return type, and parameter variable declarations
    if cursor.kind != K.LAMBDA_EXPR:
        ret_t = cursor.result_type
        if ret_t is not None and ret_t.kind != ci.TypeKind.INVALID and ret_t.kind != ci.TypeKind.VOID:
            _record_type(ret_t, "return_type", None)
    for pch in cursor.get_children():
        if pch.kind == K.PARM_DECL:
            prng = _make_range(pch.extent, expected_file, len(file_bytes))
            _record_var_ref(pch, VariableUsageKind.DECLARATION, False, prng, prng.availability is not MetadataAvailability.AVAILABLE)
            _record_type(pch.type, "parameter", prng)

    def walk(
        node: ci.Cursor,
        parent_id: Optional[str],
        in_ct: bool,
        *,
        is_else_if: bool = False,
        else_of: Optional[str] = None,
        skip_direct_ctor_call: bool = False,
        usage_hint: Optional[VariableUsageKind] = None,
        in_cond: bool = False,
    ) -> None:
        k = node.kind
        if k == K.LAMBDA_EXPR:
            _record_lambda_captures(node)
            return
        if k in _NESTED_STOP_KINDS or k in _COMPILE_TIME_SKIP_KINDS:
            return

        skip_ctor_in_children = False
        if k in _CALL_KINDS:
            if not (skip_direct_ctor_call and k == K.CALL_EXPR):
                skip_ctor_in_children = _record_call(node, k)
            if k == K.CXX_NEW_EXPR:
                _record_type(node.type, "allocation", _make_range(node.extent, expected_file, len(file_bytes)))

        if k == K.VAR_DECL:
            vrng = _make_range(node.extent, expected_file, len(file_bytes))
            _record_var_ref(node, VariableUsageKind.DECLARATION, in_cond, vrng, vrng.availability is not MetadataAvailability.AVAILABLE)
            _record_type(node.type, "local_var", vrng)
        elif k in (K.DECL_REF_EXPR, K.MEMBER_REF_EXPR):
            ref = node.referenced
            if ref is not None and ref.kind in (K.VAR_DECL, K.PARM_DECL, K.FIELD_DECL):
                rrng = _make_range(node.extent, expected_file, len(file_bytes))
                if usage_hint is not None:
                    uk = usage_hint
                elif k == K.MEMBER_REF_EXPR:
                    uk = VariableUsageKind.MEMBER_ACCESS
                elif in_cond:
                    uk = VariableUsageKind.CONDITION_USE
                else:
                    uk = VariableUsageKind.READ
                _record_var_ref(ref, uk, in_cond, rrng, rrng.availability is not MetadataAvailability.AVAILABLE)
                if k == K.MEMBER_REF_EXPR:
                    _record_type(node.type, "member", rrng)
        elif k in (K.TYPE_REF, K.TEMPLATE_REF):
            _record_type(node.type, "expression", _make_range(node.extent, expected_file, len(file_bytes)))

        if k not in _BRANCH_NODE_KINDS:
            if k == K.COMPOUND_ASSIGNMENT_OPERATOR:
                ch_list = list(node.get_children())
                if len(ch_list) == 2:
                    walk(ch_list[0], parent_id, in_ct, usage_hint=VariableUsageKind.READ_WRITE, in_cond=in_cond)
                    walk(ch_list[1], parent_id, in_ct, usage_hint=VariableUsageKind.READ, in_cond=in_cond)
                    return
            elif k == K.UNARY_OPERATOR:
                u_hint = _unary_usage(node) or usage_hint
                for g in node.get_children():
                    walk(g, parent_id, in_ct, usage_hint=u_hint, in_cond=in_cond)
                return
            elif k == K.ARRAY_SUBSCRIPT_EXPR:
                ch_list = list(node.get_children())
                if len(ch_list) == 2:
                    walk(ch_list[0], parent_id, in_ct, usage_hint=VariableUsageKind.ARRAY_INDEX, in_cond=in_cond)
                    walk(ch_list[1], parent_id, in_ct, usage_hint=VariableUsageKind.READ, in_cond=in_cond)
                    return
            elif k == K.CALL_EXPR:
                ch_list = list(node.get_children())
                if ch_list:
                    walk(ch_list[0], parent_id, in_ct, skip_direct_ctor_call=skip_ctor_in_children, in_cond=in_cond)
                    for arg_c in ch_list[1:]:
                        walk(arg_c, parent_id, in_ct, skip_direct_ctor_call=skip_ctor_in_children, usage_hint=VariableUsageKind.CALL_ARGUMENT, in_cond=in_cond)
                    return
            for g in node.get_children():
                walk(g, parent_id, in_ct, skip_direct_ctor_call=skip_ctor_in_children, usage_hint=usage_hint, in_cond=in_cond)
            return

        rng = _make_range(node.extent, expected_file, len(file_bytes))
        orig, mprov = _node_provenance(node, rng)
        ch = list(node.get_children())

        if k == K.IF_STMT:
            ct_if = _is_if_constexpr(rng, file_bytes)
            kind_str = "if_constexpr" if ct_if else ("else_if" if is_else_if else "if")
            cond_node = ch[0] if len(ch) >= 1 else None
            then_node = ch[1] if len(ch) >= 2 else None
            else_node = ch[2] if len(ch) >= 3 else None
            if len(ch) >= 4:
                cond_node, then_node, else_node = ch[1], ch[2], ch[3]
            ccn_stat, counts_ccn, excl_ccn, excl_r = _ccn_fields(orig, in_ct)
            fid = add_fact(BranchConditionFact(
                fact_id=next_br_id(),
                construct_kind=kind_str,
                condition=_cond_info(cond_node, parent_macro=mprov, parent_origin=orig),
                source_range=rng,
                body_range=_make_range(then_node.extent, expected_file, len(file_bytes)) if then_node else None,
                parent_fact_id=parent_id,
                associated_info=else_of or ("has_else" if else_node is not None else None),
                origin=orig,
                macro_provenance=mprov,
                ccn_status=ccn_stat,
                is_compile_time=in_ct or ct_if,
                counts_as_ccn_decision=counts_ccn,
                excluded_from_ccn=excl_ccn,
                exclusion_reason=excl_r,
                availability=MetadataAvailability.AVAILABLE if rng.availability is MetadataAvailability.AVAILABLE else MetadataAvailability.PARTIAL,
            ))
            if len(ch) >= 4:
                walk(ch[0], fid, in_ct)
            if cond_node is not None:
                walk(cond_node, fid, in_ct or ct_if, in_cond=True)
            if then_node is not None:
                walk(then_node, fid, in_ct)
            if else_node is not None:
                if else_node.kind == K.IF_STMT:
                    walk(else_node, fid, in_ct, is_else_if=True, else_of=f"else_of:{fid}")
                else:
                    else_rng = _make_range(else_node.extent, expected_file, len(file_bytes))
                    efid = add_fact(BranchConditionFact(
                        fact_id=next_br_id(),
                        construct_kind="else",
                        condition=ConditionSourceInfo(
                            origin=orig,
                            availability=MetadataAvailability.NOT_APPLICABLE,
                            reason="else branch has no separate condition",
                        ),
                        source_range=else_rng,
                        body_range=else_rng,
                        parent_fact_id=fid,
                        associated_info=f"else_of:{fid}",
                        origin=orig,
                        macro_provenance=mprov,
                        ccn_status=CcnContributionStatus.EXCLUDED_BY_EXISTING_CONVENTION,
                        is_compile_time=in_ct,
                        counts_as_ccn_decision=False,
                        excluded_from_ccn=True,
                        exclusion_reason="else branch does not add an extra CCN decision",
                        availability=MetadataAvailability.AVAILABLE if else_rng.availability is MetadataAvailability.AVAILABLE else MetadataAvailability.PARTIAL,
                    ))
                    walk(else_node, efid, in_ct)
            return

        if k == K.FOR_STMT:
            body_node = ch[-1] if ch else None
            cond_node = next((g for g in ch[:-1] if g.kind.is_expression()), None) if len(ch) >= 2 else None
            ccn_stat, counts_ccn, excl_ccn, excl_r = _ccn_fields(orig, in_ct)
            fid = add_fact(BranchConditionFact(
                fact_id=next_br_id(),
                construct_kind="for",
                condition=_cond_info(cond_node, "for loop without explicit condition", parent_macro=mprov, parent_origin=orig),
                source_range=rng,
                body_range=_make_range(body_node.extent, expected_file, len(file_bytes)) if body_node else None,
                parent_fact_id=parent_id,
                origin=orig,
                macro_provenance=mprov,
                ccn_status=ccn_stat,
                is_compile_time=in_ct,
                counts_as_ccn_decision=counts_ccn,
                excluded_from_ccn=excl_ccn,
                exclusion_reason=excl_r,
            ))
            for g in ch:
                walk(g, fid, in_ct, in_cond=(cond_node is not None and g == cond_node))
            return

        if k == K.CXX_FOR_RANGE_STMT:
            body_node = ch[-1] if ch else None
            range_node = ch[1] if len(ch) >= 2 else None
            ccn_stat, counts_ccn, excl_ccn, excl_r = _ccn_fields(orig, in_ct)
            fid = add_fact(BranchConditionFact(
                fact_id=next_br_id(),
                construct_kind="range_for",
                condition=_cond_info(range_node, parent_macro=mprov, parent_origin=orig),
                source_range=rng,
                body_range=_make_range(body_node.extent, expected_file, len(file_bytes)) if body_node else None,
                parent_fact_id=parent_id,
                origin=orig,
                macro_provenance=mprov,
                ccn_status=ccn_stat,
                is_compile_time=in_ct,
                counts_as_ccn_decision=counts_ccn,
                excluded_from_ccn=excl_ccn,
                exclusion_reason=excl_r,
            ))
            for g in ch:
                walk(g, fid, in_ct)
            return

        if k == K.WHILE_STMT:
            cond_node = ch[0] if len(ch) >= 1 else None
            body_node = ch[-1] if len(ch) >= 2 else None
            ccn_stat, counts_ccn, excl_ccn, excl_r = _ccn_fields(orig, in_ct)
            fid = add_fact(BranchConditionFact(
                fact_id=next_br_id(),
                construct_kind="while",
                condition=_cond_info(cond_node, parent_macro=mprov, parent_origin=orig),
                source_range=rng,
                body_range=_make_range(body_node.extent, expected_file, len(file_bytes)) if body_node else None,
                parent_fact_id=parent_id,
                origin=orig,
                macro_provenance=mprov,
                ccn_status=ccn_stat,
                is_compile_time=in_ct,
                counts_as_ccn_decision=counts_ccn,
                excluded_from_ccn=excl_ccn,
                exclusion_reason=excl_r,
            ))
            for g in ch:
                walk(g, fid, in_ct, in_cond=(cond_node is not None and g == cond_node))
            return

        if k == K.DO_STMT:
            body_node = ch[0] if len(ch) >= 1 else None
            cond_node = ch[-1] if len(ch) >= 2 else None
            const_zero = cond_node is not None and _eval_int(cond_node) == 0
            ccn_stat, counts_ccn, excl_ccn, excl_r = _ccn_fields(
                orig, in_ct, convention_excluded=const_zero,
                excl_reason="do { ... } while (0) idiom runs once and is excluded from CCN",
            )
            fid = add_fact(BranchConditionFact(
                fact_id=next_br_id(),
                construct_kind="do_while",
                condition=_cond_info(cond_node, parent_macro=mprov, parent_origin=orig),
                source_range=rng,
                body_range=_make_range(body_node.extent, expected_file, len(file_bytes)) if body_node else None,
                parent_fact_id=parent_id,
                origin=orig,
                macro_provenance=mprov,
                ccn_status=ccn_stat,
                is_compile_time=in_ct,
                counts_as_ccn_decision=counts_ccn,
                excluded_from_ccn=excl_ccn,
                exclusion_reason=excl_r,
            ))
            for g in ch:
                walk(g, fid, in_ct, in_cond=(cond_node is not None and g == cond_node))
            return

        if k == K.SWITCH_STMT:
            cond_node = ch[0] if len(ch) >= 1 else None
            body_node = ch[-1] if len(ch) >= 2 else None
            fid = add_fact(BranchConditionFact(
                fact_id=next_br_id(),
                construct_kind="switch",
                condition=_cond_info(cond_node, parent_macro=mprov, parent_origin=orig),
                source_range=rng,
                body_range=_make_range(body_node.extent, expected_file, len(file_bytes)) if body_node else None,
                parent_fact_id=parent_id,
                origin=orig,
                macro_provenance=mprov,
                ccn_status=CcnContributionStatus.EXCLUDED_BY_EXISTING_CONVENTION,
                is_compile_time=in_ct,
                counts_as_ccn_decision=False,
                excluded_from_ccn=True,
                exclusion_reason="switch header does not add CCN; each case adds +1",
            ))
            for g in ch:
                walk(g, fid, in_ct, in_cond=(cond_node is not None and g == cond_node))
            return

        if k == K.CASE_STMT:
            body_node = ch[-1] if ch else None
            is_range = len(ch) >= 3
            ccn_stat, counts_ccn, excl_ccn, excl_r = _ccn_fields(orig, in_ct)
            if is_range:
                lo_node, hi_node = ch[0], ch[1]
                lo_rng = _make_range(lo_node.extent, expected_file, len(file_bytes))
                hi_rng = _make_range(hi_node.extent, expected_file, len(file_bytes))
                lo_expr = _slice_range(lo_rng, file_bytes)
                hi_expr = _slice_range(hi_rng, file_bytes)
                lo_val = _eval_int(lo_node)
                hi_val = _eval_int(hi_node)
                ell_rng = None
                if (lo_rng.end_offset is not None and hi_rng.start_offset is not None
                        and lo_rng.end_offset <= hi_rng.start_offset <= len(file_bytes)):
                    ell_rng = SourceRangeInfo(
                        file=expected_file,
                        start_line=lo_rng.end_line,
                        end_line=hi_rng.start_line,
                        start_col=lo_rng.end_col,
                        end_col=hi_rng.start_col,
                        start_offset=lo_rng.end_offset,
                        end_offset=hi_rng.start_offset,
                        availability=MetadataAvailability.AVAILABLE,
                    )
                full_cond_text = f"{lo_expr} ... {hi_expr}" if (lo_expr and hi_expr) else None
                cinfo = ConditionSourceInfo(
                    text=full_cond_text,
                    source_range=SourceRangeInfo(
                        file=expected_file,
                        start_line=lo_rng.start_line,
                        end_line=hi_rng.end_line,
                        start_col=lo_rng.start_col,
                        end_col=hi_rng.end_col,
                        start_offset=lo_rng.start_offset,
                        end_offset=hi_rng.end_offset,
                        availability=MetadataAvailability.AVAILABLE if (lo_rng.start_offset is not None and hi_rng.end_offset is not None) else MetadataAvailability.PARTIAL,
                    ),
                    origin=orig,
                    availability=MetadataAvailability.AVAILABLE if full_cond_text else MetadataAvailability.PARTIAL,
                )
                case_rng_info = CaseRangeInfo(
                    is_range=True,
                    lower_expr=lo_expr,
                    upper_expr=hi_expr,
                    lower_value=lo_val,
                    upper_value=hi_val,
                    ellipsis_range=ell_rng,
                    availability=MetadataAvailability.AVAILABLE if (lo_expr and hi_expr) else MetadataAvailability.PARTIAL,
                )
                assoc = f"case_range:{full_cond_text}" if full_cond_text else "case_range"
            else:
                lab_node = ch[0] if len(ch) >= 2 else None
                cinfo = _cond_info(lab_node, parent_macro=mprov, parent_origin=orig)
                case_rng_info = CaseRangeInfo(
                    is_range=False,
                    lower_expr=cinfo.text,
                    lower_value=_eval_int(lab_node) if lab_node is not None else None,
                    availability=cinfo.availability,
                )
                assoc = f"case_label:{cinfo.text}" if cinfo.text else None

            fid = add_fact(BranchConditionFact(
                fact_id=next_br_id(),
                construct_kind="case",
                condition=cinfo,
                source_range=rng,
                body_range=_make_range(body_node.extent, expected_file, len(file_bytes)) if body_node else None,
                parent_fact_id=parent_id,
                associated_info=assoc,
                origin=orig,
                macro_provenance=mprov,
                case_range=case_rng_info,
                ccn_status=ccn_stat,
                is_compile_time=in_ct,
                counts_as_ccn_decision=counts_ccn,
                excluded_from_ccn=excl_ccn,
                exclusion_reason=excl_r,
            ))
            if body_node is not None:
                walk(body_node, fid, in_ct)
            return

        if k == K.DEFAULT_STMT:
            body_node = ch[-1] if ch else None
            fid = add_fact(BranchConditionFact(
                fact_id=next_br_id(),
                construct_kind="default",
                condition=ConditionSourceInfo(
                    origin=orig,
                    availability=MetadataAvailability.NOT_APPLICABLE,
                    reason="default branch has no condition",
                ),
                source_range=rng,
                body_range=_make_range(body_node.extent, expected_file, len(file_bytes)) if body_node else None,
                parent_fact_id=parent_id,
                origin=orig,
                macro_provenance=mprov,
                ccn_status=CcnContributionStatus.EXCLUDED_BY_EXISTING_CONVENTION,
                is_compile_time=in_ct,
                counts_as_ccn_decision=False,
                excluded_from_ccn=True,
                exclusion_reason="default branch does not add an extra CCN decision",
            ))
            for g in ch:
                walk(g, fid, in_ct)
            return

        if k == K.CXX_CATCH_STMT:
            param_node = ch[0] if len(ch) >= 2 else None
            body_node = ch[-1] if ch else None
            ccn_stat, counts_ccn, excl_ccn, excl_r = _ccn_fields(orig, in_ct)
            fid = add_fact(BranchConditionFact(
                fact_id=next_br_id(),
                construct_kind="catch",
                condition=_cond_info(param_node, "catch(...)", parent_macro=mprov, parent_origin=orig),
                source_range=rng,
                body_range=_make_range(body_node.extent, expected_file, len(file_bytes)) if body_node else None,
                parent_fact_id=parent_id,
                origin=orig,
                macro_provenance=mprov,
                ccn_status=ccn_stat,
                is_compile_time=in_ct,
                counts_as_ccn_decision=counts_ccn,
                excluded_from_ccn=excl_ccn,
                exclusion_reason=excl_r,
            ))
            if body_node is not None:
                walk(body_node, fid, in_ct)
            return

        if k == K.CONDITIONAL_OPERATOR:
            cond_node = ch[0] if len(ch) >= 1 else None
            ccn_stat, counts_ccn, excl_ccn, excl_r = _ccn_fields(orig, in_ct)
            fid = add_fact(BranchConditionFact(
                fact_id=next_br_id(),
                construct_kind="ternary",
                condition=_cond_info(cond_node, parent_macro=mprov, parent_origin=orig),
                source_range=rng,
                parent_fact_id=parent_id,
                origin=orig,
                macro_provenance=mprov,
                ccn_status=ccn_stat,
                is_compile_time=in_ct,
                counts_as_ccn_decision=counts_ccn,
                excluded_from_ccn=excl_ccn,
                exclusion_reason=excl_r,
            ))
            for g in ch:
                walk(g, fid, in_ct, in_cond=(cond_node is not None and g == cond_node))
            return

        if k == K.BINARY_OPERATOR and len(ch) == 2:
            op = lib.clang_getCursorBinaryOperatorKind(node)
            if op == _OP_ASSIGN:
                walk(ch[0], parent_id, in_ct, usage_hint=VariableUsageKind.WRITE, in_cond=in_cond)
                walk(ch[1], parent_id, in_ct, usage_hint=VariableUsageKind.READ, in_cond=in_cond)
                return
            if op in (_OP_LAND, _OP_LOR):
                kind_str = "logical_and" if op == _OP_LAND else "logical_or"
                assoc = None
                if is_cpp:
                    lhs_rng = _make_range(ch[0].extent, expected_file, len(file_bytes))
                    rhs_rng = _make_range(ch[1].extent, expected_file, len(file_bytes))
                    if (lhs_rng.end_offset is not None and rhs_rng.start_offset is not None
                            and lhs_rng.end_offset <= rhs_rng.start_offset <= len(file_bytes)):
                        between = file_bytes[lhs_rng.end_offset:rhs_rng.start_offset].decode("utf-8", errors="replace")
                        if op == _OP_LAND and "and" in between.split():
                            assoc = "alternative_token:and"
                        elif op == _OP_LOR and "or" in between.split():
                            assoc = "alternative_token:or"
                ccn_stat, counts_ccn, excl_ccn, excl_r = _ccn_fields(orig, in_ct)
                fid = add_fact(BranchConditionFact(
                    fact_id=next_br_id(),
                    construct_kind=kind_str,
                    condition=_cond_info(node, parent_macro=mprov, parent_origin=orig, known_rng=rng),
                    source_range=rng,
                    parent_fact_id=parent_id,
                    associated_info=assoc,
                    origin=orig,
                    macro_provenance=mprov,
                    ccn_status=ccn_stat,
                    is_compile_time=in_ct,
                    counts_as_ccn_decision=counts_ccn,
                    excluded_from_ccn=excl_ccn,
                    exclusion_reason=excl_r,
                ))
                for g in ch:
                    walk(g, fid, in_ct, in_cond=True)
                return

        for g in ch:
            walk(g, parent_id, in_ct, in_cond=in_cond)

    for root in _function_roots(cursor):
        walk(root, None, False)

    final_facts = [
        BranchConditionFact(
            fact_id=f.fact_id,
            construct_kind=f.construct_kind,
            function_id=f.function_id,
            condition=f.condition,
            source_range=f.source_range,
            body_range=f.body_range,
            parent_fact_id=f.parent_fact_id,
            child_fact_ids=list(children_map.get(f.fact_id, [])),
            associated_info=f.associated_info,
            configuration=f.configuration,
            origin=f.origin,
            macro_provenance=f.macro_provenance,
            case_range=f.case_range,
            ccn_status=f.ccn_status,
            is_compile_time=f.is_compile_time,
            counts_as_ccn_decision=f.counts_as_ccn_decision,
            excluded_from_ccn=f.excluded_from_ccn,
            exclusion_reason=f.exclusion_reason,
            availability=f.availability,
            reason=f.reason,
        )
        for f in facts
    ]
    var_deps: List[VariableDependency] = []
    for dh in vars_order:
        var_counter[0] += 1
        dinfo = vars_decls[dh]
        rlist = vars_refs[dh]
        var_deps.append(VariableDependency(
            dependency_id=f"var-{var_counter[0]:04d}",
            declaration=dinfo,
            references=rlist,
            resolution_status=MetadataAvailability.AVAILABLE if dinfo.usr else MetadataAvailability.PARTIAL,
            availability=MetadataAvailability.AVAILABLE,
        ))

    type_deps: List[TypeDependency] = []
    for tkey in types_order:
        type_counter[0] += 1
        tm = types_meta[tkey]
        trefs = types_refs[tkey]
        type_deps.append(TypeDependency(
            dependency_id=f"type-{type_counter[0]:04d}",
            type_spelling=tm["type_spelling"],
            canonical_type=tm["canonical_type"],
            type_category=tm["type_category"],
            decl_name=tm["decl_name"],
            decl_usr=tm["decl_usr"],
            is_typedef=tm["is_typedef"],
            underlying_type=tm["underlying_type"],
            pointer_depth=tm["pointer_depth"],
            reference_kind=tm["reference_kind"],
            is_const=tm["is_const"],
            is_volatile=tm["is_volatile"],
            is_restrict=tm["is_restrict"],
            is_array=tm["is_array"],
            array_size=tm["array_size"],
            template_arguments=tm["template_arguments"],
            base_classes=tm["base_classes"],
            is_incomplete=tm["is_incomplete"],
            declaration_range=tm["declaration_range"],
            references=trefs,
            ownership=tm["ownership"],
            resolution_status=MetadataAvailability.PARTIAL if tm["is_incomplete"] else MetadataAvailability.AVAILABLE,
            availability=MetadataAvailability.PARTIAL if tm["is_incomplete"] else MetadataAvailability.AVAILABLE,
            reason="Incomplete type declaration" if tm["is_incomplete"] else None,
        ))

    return (
        final_facts,
        MetadataAvailability.AVAILABLE,
        None,
        calls,
        MetadataAvailability.AVAILABLE,
        None,
        var_deps,
        MetadataAvailability.AVAILABLE,
        None,
        type_deps,
        MetadataAvailability.AVAILABLE,
        None,
    )
