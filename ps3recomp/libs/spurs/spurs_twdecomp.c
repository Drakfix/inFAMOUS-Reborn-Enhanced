/* Diagnostic storage shared by the SPU workers, PPU wait hook and renderer. */
#include "spurs_twdecomp.h"

#ifdef _WIN32
#include <stdio.h>
#include <string.h>

static int configured = -1;
static long running[16];
/* Indices 0..15 are workloads, 16 is a wait without a known workload. */
static long long totals[17][TW_BUCKETS];

int spurs_twdecomp_enabled(void)
{
    int on = __atomic_load_n(&configured, __ATOMIC_RELAXED);
    if (on < 0) {
        on = bench_diag_flag("TWDECOMP") && bench_diag_flag("PS3_TELEM");
        __atomic_store_n(&configured, on, __ATOMIC_RELAXED);
    }
    return on;
}

int spurs_twdecomp_lane_enter(unsigned wid)
{
    if ((wid != 2 && wid != 6 && wid != 9) || !spurs_twdecomp_enabled() ||
        !bench_diag_phase_on(g_ab_phase)) return 0;
    __atomic_add_fetch(&running[wid], 1, __ATOMIC_RELAXED);
    return 1;
}

void spurs_twdecomp_lane_leave(unsigned wid)
{
    __atomic_sub_fetch(&running[wid], 1, __ATOMIC_RELAXED);
}

int spurs_twdecomp_lane_running(unsigned wid)
{
    return __atomic_load_n(&running[wid], __ATOMIC_RELAXED) > 0;
}

void spurs_twdecomp_add(unsigned wid, const long long *us)
{
    for (int i = 0; i < TW_BUCKETS; i++)
        if (us[i]) __atomic_add_fetch(&totals[wid][i], us[i], __ATOMIC_RELAXED);
}

static void report(int phase, unsigned frames, long long window[17][TW_BUCKETS], double known)
{
    static const unsigned targets[] = {2, 6, 9};
    long long classified = 0, unknown = 0, other = 0, nonmain = 0;
    const double scale = 0.001 / frames;
    for (unsigned i = 0; i < sizeof targets / sizeof targets[0]; i++) {
        const unsigned wid = targets[i];
        const long long *t = window[wid];
        fprintf(stderr, "[TWDECOMP] phase=%d frames=%u wid=%u exec=%.6f pickup=%.6f idle=%.6f unknown=%.6f\n",
                phase, frames, wid, t[TW_EXEC] * scale, t[TW_PICKUP] * scale,
                t[TW_IDLE] * scale, t[TW_UNKNOWN] * scale);
        classified += t[TW_EXEC] + t[TW_PICKUP] + t[TW_IDLE];
        unknown += t[TW_UNKNOWN];
    }
    for (unsigned wid = 0; wid <= 16; wid++) {
        other += window[wid][TW_OTHER];
        nonmain += window[wid][TW_NONMAIN];
    }
    const double accounted = (classified + unknown + other + nonmain) * scale;
    fprintf(stderr, "[TWDECOMP] phase=%d frames=%u total=%.6f classified=%.6f unknown=%.6f other=%.6f nonmain=%.6f accounted=%.6f\n",
            phase, frames, known / frames, classified * scale, unknown * scale,
            other * scale, nonmain * scale, accounted);
}

/* Use the RFBOUND world-frame filter and the same independently measured tw(all).
 * Skip the interval spanning a phase boundary in both streams. */
void spurs_twdecomp_frame(int phase, int world, double tw_ms)
{
    if (!spurs_twdecomp_enabled()) return;
    static int prior = -1, seen_world;
    static unsigned frames;
    static double known;
    static long long last[17][TW_BUCKETS], window[17][TW_BUCKETS];
    const int tracking = bench_diag_phase_on(phase);
    const int take = phase == prior && tracking && world && seen_world;
    if (prior != phase) {
        if (frames) report(prior, frames, window, known);
        memset(window, 0, sizeof window);
        frames = 0;
        known = 0;
        prior = phase;
    }
    seen_world |= world;
    if (!tracking) return;
    for (unsigned wid = 0; wid <= 16; wid++) {
        for (int b = 0; b < TW_BUCKETS; b++) {
            const long long now = __atomic_load_n(&totals[wid][b], __ATOMIC_RELAXED);
            if (take) window[wid][b] += now - last[wid][b];
            last[wid][b] = now;
        }
    }
    if (take) { frames++; known += tw_ms; }
}
#endif
