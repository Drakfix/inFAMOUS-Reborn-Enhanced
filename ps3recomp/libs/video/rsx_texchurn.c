#include "rsx_texchurn.h"
#include "../../include/ps3emu/bench_diag.h"
#ifdef _WIN32
#include <stdio.h>
#include <string.h>

_Thread_local int g_rsx_texchurn_active;
/* All calls are on the renderer. Worker hashes are counted at harvest. */
enum { HASHES, FRESH, CHECKED, CHANGED, UNCHANGED, PREFETCHED, TAKEN, SKIPS, UPPER, STALE, METRICS };
static unsigned long long frame[METRICS], window[METRICS];
static unsigned frames;
static int phase = -1, configured = -1;

static void report(void)
{
    fprintf(stderr, "[TEXCHURN] phase=%d frames=%u hashed=%llu changed=%llu unchanged=%llu fresh=%llu "
            "unused=%llu checks=%llu valid=%llu potential=%llu stale_epoch=%llu\n",
            phase, frames, window[HASHES], window[CHANGED], window[UNCHANGED], window[FRESH],
            window[PREFETCHED] - window[TAKEN], window[CHECKED], window[SKIPS], window[UPPER], window[STALE]);
}

void rsx_texchurn_begin(unsigned draws)
{
    if (configured < 0) configured = bench_diag_flag("TEXCHURN");
    if (!configured) return;
    const int next = g_ab_phase;
    if (next != phase) {
        if (frames) report();
        memset(window, 0, sizeof window);
        frames = 0;
        phase = next;
    }
    g_rsx_texchurn_active = draws >= 500 && bench_diag_phase_on(next);
    if (g_rsx_texchurn_active) memset(frame, 0, sizeof frame);
}

void rsx_texchurn_end(void)
{
    if (g_rsx_texchurn_active && g_ab_phase == phase) {
        frames++;
        for (int i = 0; i < METRICS; i++) window[i] += frame[i];
    }
    g_rsx_texchurn_active = 0;
}

void rsx_texchurn_fresh(void)
{
    frame[HASHES]++;
    frame[FRESH]++;
}

void rsx_texchurn_prefetched(unsigned count)
{
    frame[HASHES] += count;
    frame[PREFETCHED] += count;
}

void rsx_texchurn_check(int prefetched, int changed, int historically_clean, int eligible, int epoch_lag)
{
    frame[TAKEN] += prefetched;
    frame[HASHES] += !prefetched;
    frame[CHECKED]++;
    frame[changed ? CHANGED : UNCHANGED]++;
    frame[UPPER] += !changed && eligible;
    frame[SKIPS] += !changed && historically_clean;
    frame[STALE] += eligible && epoch_lag;
}
#endif
