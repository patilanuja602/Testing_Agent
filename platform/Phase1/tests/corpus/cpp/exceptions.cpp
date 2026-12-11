// Phase 1 verification corpus: exception handling (hand-derived only: GCC's CFG adds exceptional edges, so it is
// not a comparable oracle for these functions). Validity: g++ -std=c++20 -fsyntax-only exceptions.cpp
int risky(int x);

int ex_single_catch(int a) { /* S ex_single_catch */
    try {
        return risky(a);
    } catch (int e) {
        return e;
    }
} /* E ex_single_catch */

int ex_two_catches_and_if(int a) { /* S ex_two_catches_and_if */
    try {
        if (a) {
            throw 1;
        }
    } catch (int e) {
        return e;
    } catch (...) {
        return -1;
    }
    return 0;
} /* E ex_two_catches_and_if */

int ex_nested_try(int a) { /* S ex_nested_try */
    try {
        try {
            risky(a);
        } catch (const char *) {
            return 1;
        }
    } catch (...) {
        return 2;
    }
    return 0;
} /* E ex_nested_try */

int ex_throw_only(int a) { /* S ex_throw_only */
    throw a;
} /* E ex_throw_only */

struct Guarded {
    int v;
    Guarded(int a) try : v(a > 0 ? a : risky(a)) { /* S Guarded::Guarded */
    } catch (...) {
        throw;
    } /* E Guarded::Guarded */
};
