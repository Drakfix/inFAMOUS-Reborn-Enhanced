#ifndef PS3EMU_RSX_TEXCHURN_H
#define PS3EMU_RSX_TEXCHURN_H
#ifdef _WIN32
extern _Thread_local int g_rsx_texchurn_active;
void rsx_texchurn_begin(unsigned draws);
void rsx_texchurn_end(void);
void rsx_texchurn_fresh(void);
void rsx_texchurn_prefetched(unsigned count);
void rsx_texchurn_check(int prefetched, int changed, int historically_clean, int eligible, int epoch_lag);
#endif
#endif
