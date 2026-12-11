/* Declarations that give the legacy token-reader snippets a compilable C context. */
#ifndef UTP_TEST_PRELUDE_H
#define UTP_TEST_PRELUDE_H
typedef struct P { struct P* next; int v; } P;
int next(P* p);
void use(int);
int open(const char*, int);
void g(void);
void check(int);
void free(void*);
#define CHECK(x) ((void)(x))
#endif
