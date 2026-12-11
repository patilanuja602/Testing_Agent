/* Phase 1 verification corpus (C). Every function: expected inventory, signature, location and CCN are
 * hand-derived in ../corpus_expected.json (with the derivation), NOT taken from the engine.
 * Validity: gcc -std=gnu17 -Wall -fsyntax-only tests/corpus/c/core.c
 * Independent oracle: McCabe E-N+2 on GCC's CFG (gcc -O0 -fdump-tree-cfg-raw), see test_corpus.py. */
#include <stdint.h>
#include <stddef.h>

#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define IN_RANGE(x, lo, hi) ((x) >= (lo) && (x) <= (hi))
#define CLAMP8(v) MIN((v), 255)
#define RETURN_IF_NULL(p) if ((p) == NULL) { return -1; }
#define FOR_EACH(i, n) for (int i = 0; i < (n); i++)
#define SAFE_ASSIGN(dst, v) do { if ((dst) != NULL) { *(dst) = (v); } } while (0)

typedef struct { volatile uint32_t status; volatile uint32_t ctrl; } Dev;
typedef int (*Handler)(int);
int pick_a(int x);
int pick_b(int x);

int c_simple(int a) { /* S c_simple */
    return a + 1;
} /* E c_simple */

int c_if_else_chain(int a) { /* S c_if_else_chain */
    if (a < 0) {
        return -1;
    } else if (a == 0) {
        return 0;
    } else if (a < 10) {
        return 1;
    } else {
        return 2;
    }
} /* E c_if_else_chain */

int c_nested(int a, int b, int c) { /* S c_nested */
    int r = 0;
    if (a) {
        if (b) {
            if (c) {
                r = 3;
            }
        }
    }
    return r;
} /* E c_nested */

int c_logical(int a, int b, int c, int d) { /* S c_logical */
    if (a && b || c && d) {
        return 1;
    }
    return 0;
} /* E c_logical */

int c_loops(int n) { /* S c_loops */
    int s = 0;
    for (int i = 0; i < n; i++) {
        s += i;
    }
    while (n > 0) {
        n--;
    }
    do {
        s++;
    } while (s < 100);
    return s;
} /* E c_loops */

int c_switch(int x) { /* S c_switch */
    switch (x) {
    case 1:
        return 10;
    case 2:
        return 20;
    case 3:
        return 30;
    default:
        return 0;
    }
} /* E c_switch */

int c_switch_no_default(int x) { /* S c_switch_no_default */
    int r = 0;
    switch (x) {
    case 1:
        r = 1;
        break;
    case 2:
        r = 2;
        break;
    }
    return r;
} /* E c_switch_no_default */

int c_ternary_nested(int a, int b) { /* S c_ternary_nested */
    return a ? (b ? 1 : 2) : 3;
} /* E c_ternary_nested */

int c_goto_cleanup(int a, int b) { /* S c_goto_cleanup */
    int r = -1;
    if (!a) {
        goto out;
    }
    if (!b) {
        goto out;
    }
    r = 0;
out:
    return r;
} /* E c_goto_cleanup */

int c_pointer_walk(const int *p, int n) { /* S c_pointer_walk */
    int count = 0;
    while (p != NULL && n-- > 0) {
        if (*p++ > 3) {
            count++;
        }
    }
    return count;
} /* E c_pointer_walk */

int c_fn_pointer(Handler cb, int x) { /* S c_fn_pointer */
    if (cb && cb(x) > 0) {
        return 1;
    }
    return 0;
} /* E c_fn_pointer */

uint32_t c_isr_status(Dev *d, uint32_t mask) { /* S c_isr_status */
    uint32_t s = d->status;
    if (s & mask) {
        d->ctrl |= (s & 0x01u) ? 0x10u : 0x20u;
        return 1u;
    }
    return 0u;
} /* E c_isr_status */

int c_state_machine(int state, int ev) { /* S c_state_machine */
    switch (state) {
    case 0:
        if (ev == 1) {
            return 1;
        }
        break;
    case 1:
        if (ev == 2 || ev == 3) {
            return 2;
        }
        break;
    case 2:
        return 0;
    default:
        break;
    }
    return state;
} /* E c_state_machine */

int c_many_paths(int a, int b, int c, int d, int e, int f, int g, int h, int i, int j, int k, int l) { /* S c_many_paths */
    int r = 0;
    if (a) r++;
    if (b) r++;
    if (c) r++;
    if (d) r++;
    if (e) r++;
    if (f) r++;
    if (g) r++;
    if (h) r++;
    if (i) r++;
    if (j) r++;
    if (k) r++;
    if (l) r++;
    return r;
} /* E c_many_paths */

static int
c_multiline_signature(int alpha,
                      int beta,
                      int gamma)
{ /* S c_multiline_signature */
    if (alpha > beta &&
        beta > gamma) {
        return 1;
    }
    return 0;
} /* E c_multiline_signature */

int c_macro_min(int a, int b) { /* S c_macro_min */
    return MIN(pick_a(a), pick_b(b));
} /* E c_macro_min */

int c_macro_nested(int v) { /* S c_macro_nested */
    return CLAMP8(pick_a(v));
} /* E c_macro_nested */

int c_macro_logical(int x) { /* S c_macro_logical */
    if (IN_RANGE(x, 1, 9)) {
        return 1;
    }
    return 0;
} /* E c_macro_logical */

int c_macro_stmt(const int *p) { /* S c_macro_stmt */
    RETURN_IF_NULL(p)
    return *p;
} /* E c_macro_stmt */

int c_macro_loop(int n) { /* S c_macro_loop */
    int s = 0;
    FOR_EACH(i, n) {
        s += i;
    }
    return s;
} /* E c_macro_loop */

void c_macro_do_while_zero(int *dst, int v) { /* S c_macro_do_while_zero */
    SAFE_ASSIGN(dst, v);
} /* E c_macro_do_while_zero */

int c_conditional_compilation(int x) { /* S c_conditional_compilation */
#ifdef UTP_NEVER_DEFINED
    if (x > 100) {
        return 100;
    }
    if (x > 50) {
        return 50;
    }
#else
    if (x > 10) {
        return 10;
    }
#endif
#if 0
    if (x < -1000) {
        return -1000;
    }
#endif
    return 0;
} /* E c_conditional_compilation */

int c_infinite_loop(int n) { /* S c_infinite_loop */
    for (;;) {
        if (n-- == 0) {
            break;
        }
    }
    return n;
} /* E c_infinite_loop */

int c_two_in_one_line(int a) { if (a) { return 1; } return 0; } int c_second_on_line(int b) { return b ? pick_a(b) : 0; } /* S/E c_two_in_one_line */

static inline int c_static_inline(unsigned x) { /* S c_static_inline */
    return (x != 0u) ? pick_b((int)x) : 0;
} /* E c_static_inline */

int c_uses_inline(unsigned x) { /* S c_uses_inline */
    return c_static_inline(x);
} /* E c_uses_inline */
