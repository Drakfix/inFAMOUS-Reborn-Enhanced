#ifndef PS3EMU_RSX_BENCH_TELEM_H
#define PS3EMU_RSX_BENCH_TELEM_H

/* Keep the legacy A/B mask fixed while the independent phase number changes. */
static int ps3_bench_telem(void)
{
    static int enabled = -1;
    if (enabled < 0) {
        const char *env = getenv("PS3_BENCH_TELEM");
        enabled = env && strcmp(env, "1") == 0;
    }
    return enabled;
}

static void rsx_bench_samples(int phase, const double *samples, unsigned count)
{
    char line[1024];
    size_t used = 0;
    for (unsigned i = 0; i < count; i++) {
        const int len = snprintf(line + used, sizeof line - used, " %.6f", samples[i]);
        if (len < 0 || (size_t)len >= sizeof line - used) return;
        used += (size_t)len;
    }
    if (used) fprintf(stderr, "[ABFRAME] phase %d:%s\n", phase, line);
}

static void rsx_bench_frame(unsigned draws, double frame_ms)
{
    extern volatile int g_ab_phase, g_abx;
    static int last_phase = -1;
    static unsigned frames, slow, pending;
    static double wall_ms, samples[32];
    const int phase = g_ab_phase;
    if (phase != last_phase) {
        if (frames >= 30) {
            rsx_bench_samples(last_phase, samples, pending);
            fprintf(stderr, "[ABFPS] phase %d x 0x%02X: %u world frames, %.2f fps, mean %.2f ms, %u frames > 50 ms\n",
                    last_phase, (unsigned)g_abx, frames, 1000.0 * frames / wall_ms, wall_ms / frames, slow);
        }
        last_phase = phase;
        frames = slow = pending = 0;
        wall_ms = 0.0;
        return;  /* The interval since the previous frame crossed the phase boundary. */
    }
    if (draws < 500) return;
    frames++;
    slow += frame_ms > 50.0;
    wall_ms += frame_ms;
    samples[pending++] = frame_ms;
    if (pending == sizeof samples / sizeof samples[0]) {
        rsx_bench_samples(phase, samples, pending);
        pending = 0;
    }
}

#endif
