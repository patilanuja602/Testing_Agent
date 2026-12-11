// Representative constructs (C++). Validity: g++ -std=c++20 -fno-exceptions -fsyntax-only conv.cpp
int ext(int x);
struct P { int x; };
int c_lambda(int n) { auto f = [](int a) { if (a) { return ext(a); } return 0; }; return f(n); }
template <typename T> int c_if_constexpr(T v) { if constexpr (sizeof(T) > 4) { return 2; } else { if (v) { return 1; } return 0; } }
template <typename... A> bool c_fold(A... a) { return (a && ...); }
template <typename T> int c_template_plain(T v) { if (v) { return ext(1); } return 0; }
int c_static_assert() { static_assert(sizeof(int) == 4 && true, "x"); return 0; }
int c_instantiate() { return c_if_constexpr(1) + c_fold(true, false, true) + c_template_plain(3) + c_lambda(1) + c_static_assert(); }
