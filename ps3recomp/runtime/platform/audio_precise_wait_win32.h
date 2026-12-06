#ifndef PS3RECOMP_AUDIO_PRECISE_WAIT_WIN32_H
#define PS3RECOMP_AUDIO_PRECISE_WAIT_WIN32_H

#include <stdint.h>
#include <windows.h>

/* Use a Windows high-resolution waitable timer so bounded audio waits keep sub-ms cadence at ~0% CPU. */
static inline void audio_precise_wait_us(uint64_t us)
{
    if (us == 0) return;
    static _Thread_local HANDLE s_hrt = NULL;
    static _Thread_local int s_hrt_init = 0;
    if (!s_hrt_init) {
        s_hrt_init = 1;
        s_hrt = CreateWaitableTimerExW(NULL, NULL,
                                       0x00000002u /* CREATE_WAITABLE_TIMER_HIGH_RESOLUTION */,
                                       TIMER_ALL_ACCESS);
        if (!s_hrt) s_hrt = CreateWaitableTimerW(NULL, TRUE, NULL);
    }
    if (s_hrt) {
        LARGE_INTEGER due;
        due.QuadPart = -(LONGLONG)us * 10LL;
        if (SetWaitableTimer(s_hrt, &due, 0, NULL, NULL, FALSE)) {
            WaitForSingleObject(s_hrt, INFINITE);
            return;
        }
    }
    Sleep(us >= 1000u ? (DWORD)(us / 1000u) : 1u);
}

static inline void audio_precise_wait_1ms(void)
{
    audio_precise_wait_us(1000u);
}

#endif
