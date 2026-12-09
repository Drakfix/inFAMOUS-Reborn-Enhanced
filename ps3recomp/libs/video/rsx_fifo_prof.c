#include "rsx_fifo_prof.h"
#include "../../include/ps3emu/bench_diag.h"

#if defined(_WIN32) && defined(__clang__)
#include <windows.h>
#include <stdio.h>
#include <string.h>

_Thread_local int g_rsx_fifo_prof_active;
/* The FIFO lock serializes drains. Only its owning thread charges scopes. */
static long long last_tick;
static enum rsx_fifo_bucket current;
static int put_phase = -1, window_phase = -1;
static unsigned puts_completed;
static long long put_ticks[FIFO_BUCKETS], ticks[FIFO_BUCKETS], known;
static int configured = -1;

static void advance(long long now)
{
    put_ticks[current] += now - last_tick;
    last_tick = now;
}

static void report(void)
{
    LARGE_INTEGER f;
    QueryPerformanceFrequency(&f);
    const double ms = 1000.0 / (double)f.QuadPart;
    fprintf(stderr, "[FIFOPROF] phase=%d puts=%u known=%.6f method=%.6f vertex=%.6f constants=%.6f "
            "texture=%.6f pipeline=%.6f record=%.6f other=%.6f\n",
            window_phase, puts_completed, known * ms, ticks[FIFO_METHOD] * ms, ticks[FIFO_VERTEX] * ms,
            ticks[FIFO_CONSTANTS] * ms, ticks[FIFO_TEXTURE] * ms, ticks[FIFO_PIPELINE] * ms,
            ticks[FIFO_RECORD] * ms, ticks[FIFO_OTHER] * ms);
}

void rsx_fifo_prof_begin(long long start, int new_put, int open_put)
{
    if (configured < 0) configured = bench_diag_flag("FIFOPROF");
    if (!configured) return;
    const int phase = g_ab_phase;
    if (phase != window_phase) {
        if (puts_completed) report();
        window_phase = phase;
        puts_completed = 0;
        known = 0;
        memset(ticks, 0, sizeof ticks);
    }
    if (new_put) {
        put_phase = bench_diag_phase_on(phase) ? phase : -1;
        memset(put_ticks, 0, sizeof put_ticks);
    }
    if (!open_put || put_phase != phase) return;
    last_tick = start;
    current = FIFO_OTHER;
    g_rsx_fifo_prof_active = 1;
}

void rsx_fifo_prof_end(long long end, int completed, long long known_ticks)
{
    if (!g_rsx_fifo_prof_active) return;
    g_rsx_fifo_prof_active = 0;
    if (g_ab_phase != put_phase) {
        put_phase = -1;
        return;
    }
    advance(end);
    if (!completed) return;
    for (int i = 0; i < FIFO_BUCKETS; i++) ticks[i] += put_ticks[i];
    known += known_ticks;
    puts_completed++;
    put_phase = -1;
}

int rsx_fifo_scope_begin(enum rsx_fifo_bucket bucket)
{
    if (current == bucket) return -1;
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    advance(now.QuadPart);
    const int previous = current;
    current = bucket;
    return previous;
}

void rsx_fifo_scope_end(int *prior)
{
    if (*prior < 0) return;
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    advance(now.QuadPart);
    current = (enum rsx_fifo_bucket)*prior;
}
#endif
