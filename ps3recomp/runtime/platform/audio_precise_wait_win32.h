#ifndef PS3RECOMP_AUDIO_PRECISE_WAIT_WIN32_H
#define PS3RECOMP_AUDIO_PRECISE_WAIT_WIN32_H

#include <windows.h>

/* Use only for the bounded audio waits that need to avoid scheduler oversleep. */
static inline void audio_precise_wait_1ms(void)
{
    LARGE_INTEGER frequency, start, now;
    QueryPerformanceFrequency(&frequency);
    QueryPerformanceCounter(&start);
    const LONGLONG deadline = start.QuadPart + (frequency.QuadPart + 999) / 1000;
    do {
        YieldProcessor();
        QueryPerformanceCounter(&now);
    } while (now.QuadPart < deadline);
}

#endif
