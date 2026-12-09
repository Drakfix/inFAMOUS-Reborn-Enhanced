#ifndef PS3EMU_RSX_FIFO_PROF_H
#define PS3EMU_RSX_FIFO_PROF_H
enum rsx_fifo_bucket {
    FIFO_METHOD, FIFO_VERTEX, FIFO_CONSTANTS, FIFO_TEXTURE, FIFO_PIPELINE,
    FIFO_RECORD, FIFO_OTHER, FIFO_BUCKETS
};
#if defined(_WIN32) && defined(__clang__)
void rsx_fifo_prof_begin(long long start, int new_put, int open_put);
void rsx_fifo_prof_end(long long end, int completed, long long known_ticks);
int rsx_fifo_scope_begin(enum rsx_fifo_bucket bucket);
void rsx_fifo_scope_end(int *prior);
extern _Thread_local int g_rsx_fifo_prof_active;
/* Scope cleanup covers early returns and preserves nested self time. */
#define RSX_FIFO_SCOPE(bucket) \
    __attribute__((cleanup(rsx_fifo_scope_end))) int fifo_prior = \
        __builtin_expect(g_rsx_fifo_prof_active, 0) ? rsx_fifo_scope_begin(bucket) : -1
#else
static inline void rsx_fifo_prof_begin(long long s, int n, int o) { (void)s; (void)n; (void)o; }
static inline void rsx_fifo_prof_end(long long e, int c, long long k) { (void)e; (void)c; (void)k; }
#define RSX_FIFO_SCOPE(bucket) ((void)0)
#endif
#endif
