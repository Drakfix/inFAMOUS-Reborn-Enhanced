#ifndef PS3EMU_BENCH_DIAG_H
#define PS3EMU_BENCH_DIAG_H

#include <stdlib.h>

extern volatile int g_ab_phase;

static inline int bench_diag_flag(const char *name)
{
    const char *value = getenv(name);
    return value && value[0] == '1' && value[1] == '\0';
}

/* A full phase number is kept on each measurement for the analyzer. */
static inline int bench_diag_phase_on(int phase)
{
    static int parity = -2;
    int selected = __atomic_load_n(&parity, __ATOMIC_RELAXED);
    if (selected == -2) {
        const char *value = getenv("DIAG_PHASE");
        selected = value && (value[0] == '0' || value[0] == '1') && !value[1]
            ? value[0] - '0' : -1;
        __atomic_store_n(&parity, selected, __ATOMIC_RELAXED);
    }
    return selected < 0 || (phase & 1) == selected;
}

#endif
