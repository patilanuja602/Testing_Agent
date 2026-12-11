// Declarations that give the legacy token-reader snippets in test_counting_convention.py a compilable
// context. They only declare names (no function bodies), so they never add functions to a result.
#pragma once
#include <cstddef>
namespace std {
struct string { string(); string(const char*); bool empty() const; };
template <class> struct function;
template <class R, class... A> struct function<R(A...)> { function(); template <class F> function(F); R operator()(A...) const; explicit operator bool() const; };
template <class T> struct vector { T* begin(); T* end(); const T* begin() const; const T* end() const; };
template <class It, class F> void for_each(It, It, F);
template <bool, class U = void> using enable_if_t = U;
}
template <class... A> int g(A&&...);
template <class... A> int h(A&&...);
template <class... A> void use(A&&...);
template <class... A> void execute(A&&...);
template <class... A> bool poll(A&&...);
template <class... A> int get(A&&...);
template <class... A> bool check(A&&...);
extern int x, y, z, c, a;
extern int (*cb)(int);
template <class> inline constexpr bool A = true;
template <class> inline constexpr bool B = true;
template <class> inline constexpr bool X = true;
template <class T> struct Box { T v; int get() const; };
struct Item {};
struct Vec { struct It { Item operator*(); It& operator++(); bool operator!=(const It&) const; }; It begin(); It end(); }; struct V { int* begin(); int* end(); };
struct Base { Base(int); };
struct B_ { };
