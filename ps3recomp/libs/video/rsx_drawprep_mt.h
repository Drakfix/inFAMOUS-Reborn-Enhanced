#ifndef PS3EMU_RSX_DRAWPREP_MT_H
#define PS3EMU_RSX_DRAWPREP_MT_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DRAWPREP_MAX_SNAPS      16384u
#define DRAWPREP_MAX_VFPLANS    2048u
#define DRAWPREP_CONST_FLOATS   (4u * 1024u * 1024u) /* 16 MB float arena */
#define DRAWPREP_TEX_UNITS      16u
#define DRAWPREP_MAX_CRUNS      32u
#define DRAWPREP_MAX_WORKERS    3u
#define DRAWPREP_MAX_SLOTS      4u   /* 0..2 = VTX_ASYNC workers, 3 = FIFO helper */
#define DRAWPREP_CHUNK_SIZE     16u

typedef struct {
    uint8_t mode;
    uint8_t type, n, local;
    uint32_t off0, stride, freq, modulo;
    uint32_t cpage;
    const uint8_t* cbase;
    float def[4];
} DrawPrepVFAttr;

typedef struct {
    DrawPrepVFAttr vfa[16];
    uint32_t vpk;
    uint8_t vf_ok;
    uint8_t pad[3];
} DrawPrepVFPlan;

typedef struct {
    uint32_t off, raw, w, h, fmt, ctrl1, mips;
    int cube;
    int set;
    uint32_t samp;
    uint32_t zf;
} DrawPrepTex;

typedef struct {
    uint16_t start;
    uint16_t len;
} DrawPrepCRun;

typedef struct {
    /* Output slots & draw identity (pre-reserved on FIFO thread) */
    uint32_t draw_idx;
    uint32_t cb_slot;
    uint32_t vcb_reuse_slot;   /* UINT32_MAX => write vp_cb from const_arena */
    uint32_t ib_off;
    uint32_t primitive;
    uint32_t first;
    uint32_t count;
    uint32_t nout;
    int32_t  vs_idx;
    uint32_t vpk;
    uint32_t vb_stride;
    uint32_t vf_plan_idx;
    uint32_t const_arena_off;  /* offset in floats into const_arena */
    uint32_t const_nruns;      /* 0 = full 512 vec4 copy, >0 = packed runs */
    DrawPrepCRun cruns[DRAWPREP_MAX_CRUNS];
    uint32_t frame_no;
    int32_t  vp_parity;
    uint8_t  merge_into_prev;
    uint8_t  tex_bound;
    uint8_t  dlss_q;
    uint8_t  drw_runact;
    uint8_t  vc_cont_old;
    uint8_t  const_full;       /* 1 if full 8KB constant copy was emitted */
    uint8_t  pad0[2];

    /* Index info */
    uint32_t index_array_offset;
    uint32_t index_array_dma;
    uint64_t drw_runih;

    /* Pre-packed / copied RSX register state (by value) */
    uint32_t fp_addr;
    int32_t  fp_exp32;
    uint32_t cull;
    uint32_t sref;
    uint32_t begin_epoch;
    uint32_t cmask;
    uint32_t mrtk;
    uint32_t alpha_ctl;
    int32_t  blend;
    uint32_t blend_key;
    uint32_t rt_off;
    uint32_t rt_w, rt_h;
    uint32_t rt_mrt[3];
    uint32_t rt_fmt;
    uint32_t zeta_off, zw, zh;
    uint32_t disp_off;
    uint32_t ct;
    float    zmin, zmax;
    float    dbmin, dbmax;
    uint32_t vp_x, vp_y, vp_w, vp_h;
    float    vp_scale_z;
    float    vp_offset_z;
    float    clip_min;
    float    clip_max;

    /* Bound textures & samplers at draw time */
    DrawPrepTex cur_texs[DRAWPREP_TEX_UNITS];
    uint32_t samp_gen;

    /* Optional CHECK golden data (valid only when DRAWPREP_MT_CHECK=1) */
    uint32_t chk_valid;
    uint32_t chk_fpcb_kwords;
    uint32_t chk_fpuc_len;
    uint32_t chk_pad;
    uint64_t chk_cb_hash;
    uint64_t chk_idx_hash;
    uint64_t chk_vtx_hash;
    uint64_t chk_fpcb_hash;
    uint64_t chk_fpuc_hash;
} DrawPrepSnap;

typedef void (*DrawPrepExecFn)(const DrawPrepSnap* snap,
                               const DrawPrepVFPlan* plan,
                               const float* const_arena);

typedef void (*DrawPrepWorkerExecFn)(int worker_slot,
                                     uint32_t snap_idx,
                                     const DrawPrepSnap* snap,
                                     const DrawPrepVFPlan* plan,
                                     const float* const_arena);

typedef void (*DrawPrepBeginBatchFn)(void);
typedef void (*DrawPrepMergeFn)(uint32_t nsnaps, uint64_t* out_dup_miss);
typedef void (*DrawPrepWakeFn)(int nwant);

typedef void (*DrawPrepCheckFn)(const DrawPrepSnap* snap,
                                uint32_t snap_idx);

/* Env-var gates (all default OFF in C). */
int rsx_drawprep_enabled(void);
int rsx_drawprep_active(void);
int rsx_drawprep_threads(void);
int rsx_drawprep_check_on(void);
uint32_t rsx_drawprep_min_batch(void);

enum DrawPrepFallback {
    DP_FB_IMM = 0,
    DP_FB_PRIM,
    DP_FB_VF,
    DP_FB_MERGE,
    DP_FB_CAP,
    DP_FB_INACTIVE,
    DP_FB_ARRAYS,
    DP_FB_COUNT
};

enum DrawPrepDrainCause {
    DP_DR_SYNC = 0,     /* rsx_vtx_sync (semaphore / 2D / render_frame / VB rewind) */
    DP_DR_MERGE,        /* BEGIN/END continuation fallback */
    DP_DR_ARRAYS,       /* d3d12_draw_arrays */
    DP_DR_CLEAR,        /* d3d12_clear_inner */
    DP_DR_SPLIT,        /* frame_split_check */
    DP_DR_CAP,          /* snapshot / const_arena / IB / draw_count capacity */
    DP_DR_PHASE,        /* A/B phase switch (DRAWPREP_MT_PHASE) */
    DP_DR_OTHER,        /* other fallback (imm, non-tri prim, !vf_ok, end_frame) */
    DP_DR_COUNT
};

/* Lifecycle & ring management (called from rsx_d3d12_backend.c on FIFO thread). */
void rsx_drawprep_register(DrawPrepExecFn exec_fn, DrawPrepCheckFn check_fn);
void rsx_drawprep_register_mt(DrawPrepWorkerExecFn worker_exec_fn,
                              DrawPrepBeginBatchFn begin_batch_fn,
                              DrawPrepMergeFn merge_fn,
                              DrawPrepWakeFn wake_fn);
void rsx_drawprep_note_fallback(int reason);

/* Worker pool entry points (called from existing VTX_ASYNC va_thread workers). */
int  rsx_drawprep_has_work(void);
int  rsx_drawprep_worker_take(int worker_slot);
void rsx_drawprep_note_worker_spin(int worker_slot, uint64_t ticks);
uint32_t rsx_drawprep_pending(void);
int rsx_drawprep_has_space(uint32_t need_const_floats);
uint32_t rsx_drawprep_intern_vfplan(const DrawPrepVFPlan* plan);
float* rsx_drawprep_alloc_consts(uint32_t nfloats, uint32_t* out_off);
DrawPrepSnap* rsx_drawprep_push_begin(void);
void rsx_drawprep_push_commit(uint64_t emit_qpc_ticks, uint32_t extra_bytes, int full_cb, int merged);
const DrawPrepSnap* rsx_drawprep_snap_at(uint32_t idx);
const DrawPrepVFPlan* rsx_drawprep_plan_at(uint32_t idx);
void rsx_drawprep_drain_ex(int cause);
static inline void rsx_drawprep_drain(void) { rsx_drawprep_drain_ex(DP_DR_OTHER); }
void rsx_drawprep_end_frame(void);

/* CHECK shadow record storage (owned by rsx_drawprep_mt.c). */
void* rsx_drawprep_chk_slot(uint32_t snap_idx, size_t rec_bytes);

#ifdef __cplusplus
}
#endif

#endif /* PS3EMU_RSX_DRAWPREP_MT_H */
