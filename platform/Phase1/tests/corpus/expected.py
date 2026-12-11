"""Expected results for the verification corpus.

Everything here was derived BY HAND from the source text of the corpus files (the derivation is next to each
value) before the engine was run on them; none of it is copied from the engine's output.  Locations come from the
``/* S label */`` / ``/* E label */`` markers in the sources.  ``oracle_symbol`` names the function in GCC's CFG
dump (used only to LOCATE it; the number comes from E - N + 2 of GCC's graph).  ``oracle_na`` states why the GCC
graph is not comparable for that function.

Signature templates may use ``{self}`` (own start line) and ``{parent}`` (start line of ``parent`` marker).
"""
from collections import namedtuple

Case = namedtuple("Case", "marker signature kind ccn derivation oracle_symbol oracle_na start_delta parent",
                  defaults=(None, None, 0, None))

VALUE_CTX = ("GCC's gimple materialises an extra branch for the last operand of a logical expression used as a "
             "value (+1 per expression); the source-level CFG and the convention count one decision per operator")


def c(label, sig, ccn, why, **kw):
    marker = kw.pop("marker", label)
    return Case(marker, sig, "function", ccn, why, kw.pop("sym", label), kw.pop("na", None), kw.pop("delta", 0), None)


C_CORE = [
    c("c_simple", "c_simple(int)", 1, "no decision"),
    c("c_if_else_chain", "c_if_else_chain(int)", 4, "1 + if + else-if + else-if (final else adds nothing)"),
    c("c_nested", "c_nested(int, int, int)", 4, "1 + three nested ifs"),
    c("c_logical", "c_logical(int, int, int, int)", 5, "1 + if + && + || + &&  (a&&b || c&&d)"),
    c("c_loops", "c_loops(int)", 4, "1 + for + while + do-while"),
    c("c_switch", "c_switch(int)", 4, "1 + case 1,2,3 (default adds nothing)"),
    c("c_switch_no_default", "c_switch_no_default(int)", 3, "1 + case 1 + case 2"),
    c("c_ternary_nested", "c_ternary_nested(int, int)", 3, "1 + outer ?: + inner ?:"),
    c("c_goto_cleanup", "c_goto_cleanup(int, int)", 3, "1 + if(!a) + if(!b); goto is not a decision"),
    c("c_pointer_walk", "c_pointer_walk(const int *, int)", 4, "1 + while + && + if"),
    c("c_fn_pointer", "c_fn_pointer(Handler, int)", 3, "1 + if + &&"),
    c("c_isr_status", "c_isr_status(Dev *, uint32_t)", 3, "1 + if + ?:"),
    c("c_state_machine", "c_state_machine(int, int)", 7, "1 + case 0,1,2 (3) + if(ev==1) + if(ev==2||ev==3) + ||"),
    c("c_many_paths", "c_many_paths(int, int, int, int, int, int, int, int, int, int, int, int)", 13,
      "1 + twelve independent ifs"),
    c("c_multiline_signature", "c_multiline_signature(int, int, int)", 3,
      "1 + if + && (condition split over two lines); the declaration starts 4 lines above the brace", delta=-4),
    c("c_macro_min", "c_macro_min(int, int)", 2, "MIN expands to ((a)<(b)?(a):(b)): 1 + ?: (project macro: counted)"),
    c("c_macro_nested", "c_macro_nested(int)", 2, "CLAMP8 -> MIN -> one ?: : 1 + 1 (nested expansion counted once)"),
    c("c_macro_logical", "c_macro_logical(int)", 3, "IN_RANGE expands to (x>=lo && x<=hi): 1 + if + && from the macro"),
    c("c_macro_stmt", "c_macro_stmt(const int *)", 2, "RETURN_IF_NULL expands to an if statement: 1 + 1"),
    c("c_macro_loop", "c_macro_loop(int)", 2, "FOR_EACH expands to a for loop: 1 + 1"),
    c("c_macro_do_while_zero", "c_macro_do_while_zero(int *, int)", 2,
      "SAFE_ASSIGN = do { if (dst != NULL) ... } while (0): 1 + the if; the do-while(0) body runs once: not a loop decision"),
    c("c_conditional_compilation", "c_conditional_compilation(int)", 2,
      "UTP_NEVER_DEFINED undefined: only the #else branch is compiled: 1 + if(x>10); #if 0 region inactive"),
    c("c_infinite_loop", "c_infinite_loop(int)", 3,
      "convention: 1 + for(;;) + if (every loop statement counts)", sym=None,
      na="for(;;) has no condition node, so E-N+2 gives 2; the convention counts every loop statement (documented)"),
    c("c_two_in_one_line", "c_two_in_one_line(int)", 2, "1 + if; two functions on one line are two entries",
      sym="c_two_in_one_line"),
    c("c_second_on_line", "c_second_on_line(int)", 2, "1 + ?:", sym="c_second_on_line", marker="c_two_in_one_line"),
    c("c_static_inline", "c_static_inline(unsigned int)", 2, "1 + ?:"),
    c("c_uses_inline", "c_uses_inline(unsigned int)", 1, "no decision (the called function is a separate entry)"),
]

NS = "outer::inner::Calculator"


def m(label, sig, kind, ccn, why, sym, na=None, delta=0, parent=None):
    return Case(label, sig, kind, ccn, why, sym, na, delta, parent)


CPP_CORE = [
    m("Calculator::add(int,int)", f"{NS}::add(int, int)", "method", 3, "1 + if + &&", "_ZN5outer5inner10Calculator3addEii"),
    m("Calculator::add(double,double)", f"{NS}::add(double, double)", "method", 3, "1 + || + ?: (overload of add)",
      "_ZN5outer5inner10Calculator3addEdd"),
    m("Calculator::Calculator(int)", f"{NS}::Calculator(int)", "constructor", 2,
      "1 + ?: in the member-initialiser list (executed by the constructor)", "_ZN5outer5inner10CalculatorC2Ei"),
    m("Calculator::Calculator()", f"{NS}::Calculator()", "constructor", 1, "delegating constructor: no decision",
      "_ZN5outer5inner10CalculatorC2Ev"),
    m("Calculator::~Calculator", f"{NS}::~Calculator()", "destructor", 2, "1 + if", "_ZN5outer5inner10CalculatorD2Ev"),
    m("Calculator::operator()", f"{NS}::operator()(int) const", "method", 2, "1 + ?:", "_ZNK5outer5inner10CalculatorclEi"),
    m("Calculator::operator==", f"{NS}::operator==(const Calculator &) const", "method", 2, "1 + &&",
      "_ZNK5outer5inner10CalculatoreqERKS1_", na=VALUE_CTX),
    m("Calculator::operator bool", f"{NS}::operator bool() const", "conversion", 2, "1 + &&",
      "_ZNK5outer5inner10CalculatorcvbEv", na=VALUE_CTX),
    m("Calculator::Nested::twice", f"{NS}::Nested::twice(int)", "method", 2, "1 + ?: (nested class member)",
      "_ZN5outer5inner10Calculator6Nested5twiceEi"),
    m("Calculator::scale", f"{NS}::scale() const", "method", 2, "1 + if (defined outside the class)",
      "_ZNK5outer5inner10Calculator5scaleEv"),
    m("operator<(P,P)", "outer::operator<(const P &, const P &)", "function", 3, "1 + || + && (free operator overload)",
      "_ZN5outerltERKNS_1PES2_", na=VALUE_CTX),
    m("sink", "sink(int &&, const int &)", "function", 2, "1 + if; the && of 'int &&' is a type, not a decision",
      "_Z4sinkOiRKi"),
    m("max_of<T>", "max_of<T>(T, T)", "function", 2, "1 + ?: (primary template, counted once as written)",
      "_Z6max_ofIiET_S0_S0_"),
    m("max_of<long>", "max_of<long>(long, long)", "function", 2, "1 + if (explicit specialisation: its own entry)",
      "_Z6max_ofIlET_S0_S0_"),
    m("Box::get", "Box<T>::get() const", "method", 2, "1 + if (class-template member)", "_ZNK3BoxIiE3getEv"),
    m("Box::value_or", "Box<T>::value_or(T) const", "method", 3, "1 + && + ?: (out-of-class member of a class template)",
      "_ZNK3BoxIiE8value_orEi"),
    m("use_lambdas", "use_lambdas(int)", "function", 1, "no decision of its own: both lambdas are separate entries",
      "_Z11use_lambdasi"),
    m("use_lambdas::lambda_outer", "use_lambdas::(lambda at line {self})(int)", "lambda", 2, "1 + ?:",
      "_ZZ11use_lambdasiENKUliE_clEi"),
    m("use_lambdas::lambda_inner", "use_lambdas::(lambda at line {parent})::(lambda at line {self})(int)", "lambda", 2,
      "1 + if (nested lambda: its own entry)", "_ZZZ11use_lambdasiENKUliE_clEiENKUliE_clEi",
      parent="use_lambdas::lambda_outer"),
    m("Holder::Holder + lambda", "Holder::Holder(int)", "constructor", 1,
      "the constructor only calls the lambda; the lambda's decision is not the constructor's", "_ZN6HolderC2Ei"),
    m("Holder::Holder + lambda", "Holder::Holder::(lambda at line {self})(int)", "lambda", 2,
      "lambda in a constructor initialiser list: 1 + if", "_ZZN6HolderC4EiENKUliE_clEi"),
    m("use_local", "use_local(int)", "function", 1, "no decision; the local class member is a separate entry",
      "_Z9use_locali"),
    m("use_local::Local::m", "use_local::Local::m(int)", "method", 2, "1 + if (member of a class declared in a function)",
      "_ZZ9use_localiEN5Local1mEi"),
    m("alt_tokens", "alt_tokens(bool, bool)", "function", 3, "1 + 'and' + 'or' ('not' is no decision)",
      "_Z10alt_tokensbb", na=VALUE_CTX),
    m("sum_arr", "sum_arr(const int (&)[4])", "function", 3, "1 + range-for + if", "_Z7sum_arrRA4_Ki"),
    m("use_pair", "use_pair(Pair)", "function", 3, "1 + if + && (structured binding)", "_Z8use_pair4Pair"),
    m("kind_of<T>", "kind_of<T>(T)", "function", 3, "pattern-level: 1 + if constexpr + inner if", None,
      na="an instantiation compiles only one branch of 'if constexpr' (CFG 2); the convention counts the template as written"),
    m("constrained<T>", "constrained<T>(T)", "function", 2,
      "1 + if; the && / || of the requires clauses are compile-time", "_Z11constrainedIiEiT_", delta=-1),
    m("all_true<A...>", "all_true<A...>(A...)", "function", 2, "1 + the && written in the fold expression", None,
      na="an instantiation expands the fold into one && per pack element (and materialises the value); the convention counts the operator written once"),
    m("deduced", "deduced(int)", "function", 2, "1 + if (trailing return type with decltype)", "_Z7deducedi"),
    m("noexcept_fn", "noexcept_fn(int)", "function", 2, "1 + ?:", "_Z11noexcept_fni"),
    m("static_assert_fn", "static_assert_fn()", "function", 1, "static_assert is compile-time: its && is not a decision",
      "_Z16static_assert_fnv"),
    m("c_linkage", "c_linkage(int)", "function", 2, "1 + if (extern \"C\" function in a C++ file)", "c_linkage"),
    m("instantiate", "instantiate()", "function", 1, "no decision (calls only)", "_Z11instantiatev"),
]
