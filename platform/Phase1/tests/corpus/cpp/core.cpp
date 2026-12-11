// Phase 1 verification corpus (C++17/20, no exceptions). Expected inventory/signature/location/CCN are
// hand-derived in ../corpus_expected.json. Validity: g++ -std=c++20 -fno-exceptions -fsyntax-only core.cpp
// Oracle: McCabe E-N+2 of GCC's CFG for functions that are instantiated/emitted (see test_corpus.py).
#include <cstddef>

int ext(int x);                          // opaque calls keep GCC from if-converting trivial ternaries
double extd(double x);

namespace outer {
namespace inner {

class Calculator {
public:
    int add(int a, int b) { /* S Calculator::add(int,int) */
        if (a > 0 && b > 0) {
            return a + b;
        }
        return 0;
    } /* E Calculator::add(int,int) */

    double add(double a, double b) { /* S Calculator::add(double,double) */
        return (a > 0 || b > 0) ? extd(a + b) : 0.0;
    } /* E Calculator::add(double,double) */

    explicit Calculator(int scale) : scale_(scale > 0 ? ext(scale) : 1) { /* S Calculator::Calculator(int) */
    } /* E Calculator::Calculator(int) */

    Calculator() : Calculator(1) {} /* S/E Calculator::Calculator() */

    ~Calculator() { /* S Calculator::~Calculator */
        if (scale_ < 0) {
            scale_ = 0;
        }
    } /* E Calculator::~Calculator */

    int operator()(int x) const { /* S Calculator::operator() */
        return x > scale_ ? ext(x) : scale_;
    } /* E Calculator::operator() */

    bool operator==(const Calculator &o) const { /* S Calculator::operator== */
        return scale_ == o.scale_ && o.scale_ != 0;
    } /* E Calculator::operator== */

    explicit operator bool() const { /* S Calculator::operator bool */
        return scale_ != 0 && scale_ < 1000;
    } /* E Calculator::operator bool */

    int scale() const;

    class Nested {
    public:
        int twice(int v) { /* S Calculator::Nested::twice */
            return v ? ext(v) * 2 : 0;
        } /* E Calculator::Nested::twice */
    };

private:
    int scale_;
};

int Calculator::scale() const { /* S Calculator::scale */
    if (scale_ > 100) {
        return 100;
    }
    return scale_;
} /* E Calculator::scale */

} // namespace inner

struct P { int x; int y; };

bool operator<(const P &a, const P &b) { /* S operator<(P,P) */
    return a.x < b.x || (a.x == b.x && a.y < b.y);
} /* E operator<(P,P) */

} // namespace outer

int sink(int &&v, const int &r) { /* S sink */
    if (v > r) {
        return v;
    }
    return r;
} /* E sink */

template <typename T>
T max_of(T a, T b) { /* S max_of<T> */
    return a > b ? T(ext(static_cast<int>(a))) : b;
} /* E max_of<T> */

template <>
long max_of<long>(long a, long b) { /* S max_of<long> */
    if (a > b) {
        return a;
    }
    return b;
} /* E max_of<long> */

template <typename T>
class Box {
public:
    T get() const { /* S Box::get */
        if (has_) {
            return v_;
        }
        return T();
    } /* E Box::get */
    T value_or(T d) const;
private:
    bool has_ = false;
    T v_{};
};

template <typename T>
T Box<T>::value_or(T d) const { /* S Box::value_or */
    return (has_ && v_ > T()) ? T(ext(static_cast<int>(v_))) : d;
} /* E Box::value_or */

int use_lambdas(int n) { /* S use_lambdas */
    auto outer_l = [&](int a) { /* S use_lambdas::lambda_outer */
        auto inner_l = [](int b) { /* S use_lambdas::lambda_inner */
            if (b) {
                return 1;
            }
            return 2;
        }; /* E use_lambdas::lambda_inner */
        return a > 0 ? inner_l(a) : 0;
    }; /* E use_lambdas::lambda_outer */
    return outer_l(n);
} /* E use_lambdas */

struct Holder {
    Holder(int a) : v(([a](int x) { if (x > a) { return 1; } return 0; })(a)) {} /* S/E Holder::Holder + lambda */
    int v;
};

int use_local(int a) { /* S use_local */
    struct Local {
        int m(int x) { /* S use_local::Local::m */
            if (x) {
                return 1;
            }
            return 0;
        } /* E use_local::Local::m */
    };
    return Local().m(a);
} /* E use_local */

bool alt_tokens(bool a, bool b) { /* S alt_tokens */
    return a and b or not a;
} /* E alt_tokens */

int sum_arr(const int (&arr)[4]) { /* S sum_arr */
    int s = 0;
    for (int x : arr) {
        if (x > 0) {
            s += x;
        }
    }
    return s;
} /* E sum_arr */

struct Pair { int a; int b; };

int use_pair(Pair p) { /* S use_pair */
    auto [x, y] = p;
    if (x && y) {
        return 1;
    }
    return 0;
} /* E use_pair */

template <typename T>
int kind_of(T v) { /* S kind_of<T> */
    if constexpr (sizeof(T) > 4) {
        return 2;
    } else {
        if (v) {
            return 1;
        }
        return 0;
    }
} /* E kind_of<T> */

template <typename T>
    requires (sizeof(T) >= 1 && true)
int constrained(T v) requires (sizeof(T) < 100 || false) { /* S constrained<T> */
    if (v) {
        return 1;
    }
    return 0;
} /* E constrained<T> */

template <typename... A>
bool all_true(A... a) { /* S all_true<A...> */
    return (a && ...);
} /* E all_true<A...> */

auto deduced(int a) -> decltype(a + 1) { /* S deduced */
    if (a) {
        return a;
    }
    return 0;
} /* E deduced */

int noexcept_fn(int a) noexcept { /* S noexcept_fn */
    return a ? ext(a) : 0;
} /* E noexcept_fn */

void static_assert_fn() { /* S static_assert_fn */
    static_assert(sizeof(int) == 4 && true, "int is 32 bit");
} /* E static_assert_fn */

extern "C" int c_linkage(int a) { /* S c_linkage */
    if (a) {
        return 1;
    }
    return 0;
} /* E c_linkage */

int instantiate() { /* S instantiate */
    outer::inner::Calculator c(2);
    outer::inner::Calculator d;
    outer::inner::Calculator::Nested n;
    outer::P p1{1, 2}, p2{3, 4};
    int arr[4] = {1, 2, 3, 4};
    Box<int> b;
    int r = c.add(1, 2) + static_cast<int>(c.add(1.0, 2.0)) + c(3) + n.twice(2) + c.scale();
    r += (c == d) + static_cast<int>(static_cast<bool>(c)) + (p1 < p2);
    r += sink(5, 3) + max_of<int>(1, 2) + static_cast<int>(max_of<long>(1, 2)) + b.get() + b.value_or(7);
    r += use_lambdas(1) + use_local(1) + alt_tokens(true, false) + sum_arr(arr) + use_pair({1, 2});
    r += kind_of(1) + constrained(1) + all_true(true, false, true) + deduced(1) + noexcept_fn(1);
    static_assert_fn();
    Holder h(1);
    return r + c_linkage(1) + h.v;
} /* E instantiate */
