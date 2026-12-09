#ifndef PS3EMU_SPURS_TWDECOMP_H
#define PS3EMU_SPURS_TWDECOMP_H

#include "../../include/ps3emu/bench_diag.h"

enum { TW_EXEC, TW_PICKUP, TW_IDLE, TW_UNKNOWN, TW_OTHER, TW_NONMAIN, TW_BUCKETS };

#ifdef _WIN32
int spurs_twdecomp_enabled(void);
int spurs_twdecomp_lane_enter(unsigned wid);
void spurs_twdecomp_lane_leave(unsigned wid);
int spurs_twdecomp_lane_running(unsigned wid);
void spurs_twdecomp_add(unsigned wid, const long long *us);
void spurs_twdecomp_frame(int phase, int world, double tw_ms);
#endif
#endif
