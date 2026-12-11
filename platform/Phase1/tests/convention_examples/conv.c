/* Representative constructs for docs/CONVENTION_COMPARISON.md (C). Run through: this engine, the v4 Lizard-based
 * engine, GCC's CFG and Clang's CFG. Validity: gcc -std=gnu17 -fsyntax-only conv.c */
#include <assert.h>
#include <stddef.h>

int sink(int x);
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define CHECKED(p) do { if ((p) == NULL) { return -1; } } while (0)

int k_for(int n)            { int s = 0; for (int i = 0; i < n; i++) { s += sink(i); } return s; }
int k_while(int n)          { int s = 0; while (n > 0) { s += sink(n); n--; } return s; }
int k_do_while(int n)       { int s = 0; do { s += sink(n); n--; } while (n > 0); return s; }
int k_do_while_zero(int n)  { do { n = sink(n); } while (0); return n; }
int k_for_forever(int n)    { for (;;) { if (sink(n--) == 0) { break; } } return n; }
int k_while_one(int n)      { while (1) { if (sink(n--) == 0) { break; } } return n; }
int k_switch(int x)         { switch (x) { case 1: return sink(1); case 2: return sink(2); case 3: return sink(3); default: return 0; } }
int k_switch_stacked(int x) { switch (x) { case 1: case 2: case 3: return sink(x); default: return 0; } }
int k_switch_default_only(int x) { switch (x) { default: return sink(x); } }
int k_and_in_if(int a, int b)    { if (a && b) { return sink(1); } return 0; }
int k_or_in_if(int a, int b)     { if (a || b) { return sink(1); } return 0; }
int k_and_value(int a, int b)    { return a && b; }
int k_ternary(int a)             { return a ? sink(a) : sink(-a); }
int k_macro_min(int a, int b)    { return MIN(sink(a), sink(b)); }
int k_macro_stmt(int *p)         { CHECKED(p); return *p; }
int k_assert(int x)              { assert(x > 0); return sink(x); }
int k_assert_and(int a, int b)   { assert(a && b); return sink(a); }
int k_if_zero(int x)             { if (0) { return sink(1); } return x; }
int k_if_one(int x)              { if (1) { return sink(1); } return x; }
int k_ifdef(int x) {
#ifdef UTP_CONV_FEATURE
    if (x > 10) { return sink(10); }
#endif
    return x;
}
