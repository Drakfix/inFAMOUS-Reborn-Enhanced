#define _CRT_SECURE_NO_WARNINGS
#include "rsx_drawprep_mt.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <Windows.h>
#endif

extern volatile int g_ab_phase;

static int dp_telem_on(void)
{
    static int v = -1;
    if (v < 0) {
        const char* e = getenv("PS3_TELEM");
        v = (e && *e == '1') ? 1 : 0;
    }
    return v;
}

static int s_dp_en = -1;
static int s_dp_phase = -2;
static int s_dp_threads = -1;
static int s_dp_check = -1;
static int s_dp_min_batch = -1;

static DrawPrepExecFn       s_exec_fn = NULL;
static DrawPrepCheckFn      s_check_fn = NULL;
static DrawPrepWorkerExecFn s_worker_exec_fn = NULL;
static DrawPrepBeginBatchFn s_begin_batch_fn = NULL;
static DrawPrepMergeFn      s_merge_fn = NULL;
static DrawPrepWakeFn       s_wake_fn = NULL;

static DrawPrepSnap*   s_snaps = NULL;
static DrawPrepVFPlan* s_plans = NULL;
static float*          s_consts = NULL;
static uint8_t*        s_chk_recs = NULL;
static size_t          s_chk_rec_stride = 0;

static uint32_t s_nsnaps = 0;
static uint32_t s_nrecs = 0;   /* non-merged draw records in current batch */
static uint32_t s_nplans = 0;
static uint32_t s_const_used = 0;
static uint32_t s_pub_snaps = 0;
static int s_in_drain = 0;

/* Step 2c: streaming chunk queue shared with existing VTX_ASYNC va_thread workers. */
#define DRAWPREP_MAX_CHUNKS ((DRAWPREP_MAX_SNAPS + DRAWPREP_CHUNK_SIZE - 1u) / DRAWPREP_CHUNK_SIZE + 4u)
typedef struct { uint32_t lo, hi; } DrawPrepChunk;
static DrawPrepChunk s_chunks[DRAWPREP_MAX_CHUNKS];
static volatile LONG s_chunk_pub = 0;
static volatile LONG s_chunk_claim = 0;
static volatile LONG s_chunk_done = 0;
static volatile LONG s_batch_active = 0;

/* Cache-line padded per-worker timing accumulators (zero false sharing). */
typedef struct __attribute__((aligned(64))) {
    volatile uint64_t busy_ticks;
    volatile uint64_t spin_ticks;
    uint64_t last_busy;
    uint64_t last_spin;
} DrawPrepWorkerTime;
static DrawPrepWorkerTime s_wtime[DRAWPREP_MAX_SLOTS];

static inline uint64_t dp_qpc_now(void)
{
#ifdef _WIN32
    LARGE_INTEGER q;
    QueryPerformanceCounter(&q);
    return (uint64_t)q.QuadPart;
#else
    return 0;
#endif
}

/* Telemetry accumulators per A/B phase window. */
#define DP_MED_MAX 512u
typedef struct {
    int phase;
    uint64_t frames;
    uint64_t drains;
    uint64_t draws;
    uint64_t min_batch_draws;
    uint64_t b1, b2_7, b8_15, b16_63, b64p;
    uint64_t dw1, dw2_7, dw8_15, dw16_63, dw64p; /* draw-weighted histogram */
    uint64_t dr_cause[DP_DR_COUNT];
    uint64_t snap_bytes;
    uint64_t full_cb;
    uint64_t snap_ticks;
    uint64_t drain_wait_ticks;
    uint64_t merge_ticks;
    uint64_t worker_busy_ticks;
    uint64_t worker_spin_ticks;
    uint64_t dup_miss;
    uint64_t fb[DP_FB_COUNT];
    uint32_t exact_hist[DP_MED_MAX + 1u]; /* 0..511 exact, 512 = 512+ */
} DrawPrepStats;

static DrawPrepStats s_st = { .phase = -1 };
static double s_qpc_to_ms = 0.0;

static void dp_init_env(void)
{
    if (s_dp_en >= 0) return;
    const char* e = getenv("DRAWPREP_MT");
    s_dp_en = (e && *e == '1') ? 1 : 0;

    e = getenv("DRAWPREP_MT_PHASE");
    s_dp_phase = (e && *e) ? (atoi(e) & 1) : -1;

    e = getenv("DRAWPREP_THREADS");
    /* Step 2c: default 3 (reuses existing VTX_ASYNC workers); 0 = Step 2b single-thread split. */
    s_dp_threads = (e && *e) ? atoi(e) : (int)DRAWPREP_MAX_WORKERS;
    if (s_dp_threads < 0) s_dp_threads = 0;
    if (s_dp_threads > (int)DRAWPREP_MAX_WORKERS) s_dp_threads = (int)DRAWPREP_MAX_WORKERS;

    e = getenv("DRAWPREP_MT_CHECK");
    s_dp_check = (e && *e == '1') ? 1 : 0;

    e = getenv("DRAWPREP_MIN_BATCH");
    s_dp_min_batch = (e && *e) ? atoi(e) : 8;
    if (s_dp_min_batch < 1) s_dp_min_batch = 1;

#ifdef _WIN32
    LARGE_INTEGER f;
    QueryPerformanceFrequency(&f);
    s_qpc_to_ms = f.QuadPart ? (1000.0 / (double)f.QuadPart) : 0.0;
#endif

    if (s_dp_en) {
        fprintf(stderr,
                "[DRAWPREP_MT] ON (threads=%d, phase=%d, check=%d, min_batch=%d)\n",
                s_dp_threads, s_dp_phase, s_dp_check, s_dp_min_batch);
    }
}

static int dp_ensure_alloc(void)
{
    if (s_snaps) return 1;
    s_snaps  = (DrawPrepSnap*)calloc(DRAWPREP_MAX_SNAPS, sizeof(DrawPrepSnap));
    s_plans  = (DrawPrepVFPlan*)calloc(DRAWPREP_MAX_VFPLANS, sizeof(DrawPrepVFPlan));
    s_consts = (float*)malloc((size_t)DRAWPREP_CONST_FLOATS * sizeof(float));
    if (!s_snaps || !s_plans || !s_consts) {
        free(s_snaps); free(s_plans); free(s_consts);
        s_snaps = NULL; s_plans = NULL; s_consts = NULL;
        return 0;
    }
    return 1;
}

int rsx_drawprep_enabled(void)
{
    if (__builtin_expect(s_dp_en < 0, 0)) dp_init_env();
    return s_dp_en;
}

int rsx_drawprep_active(void)
{
    if (__builtin_expect(s_dp_en < 0, 0)) dp_init_env();
    if (!s_dp_en || !s_exec_fn) return 0;
    if (s_dp_phase >= 0 && (g_ab_phase & 1) != s_dp_phase) return 0;
    return dp_ensure_alloc();
}

int rsx_drawprep_threads(void)
{
    if (__builtin_expect(s_dp_en < 0, 0)) dp_init_env();
    return s_dp_threads;
}

int rsx_drawprep_check_on(void)
{
    if (__builtin_expect(s_dp_en < 0, 0)) dp_init_env();
    return s_dp_check;
}

uint32_t rsx_drawprep_min_batch(void)
{
    if (__builtin_expect(s_dp_en < 0, 0)) dp_init_env();
    return (uint32_t)s_dp_min_batch;
}

void rsx_drawprep_register(DrawPrepExecFn exec_fn, DrawPrepCheckFn check_fn)
{
    s_exec_fn = exec_fn;
    s_check_fn = check_fn;
}

void rsx_drawprep_register_mt(DrawPrepWorkerExecFn worker_exec_fn,
                              DrawPrepBeginBatchFn begin_batch_fn,
                              DrawPrepMergeFn merge_fn,
                              DrawPrepWakeFn wake_fn)
{
    s_worker_exec_fn = worker_exec_fn;
    s_begin_batch_fn = begin_batch_fn;
    s_merge_fn = merge_fn;
    s_wake_fn = wake_fn;
}

int rsx_drawprep_has_work(void)
{
    return s_batch_active && (s_chunk_claim < s_chunk_pub);
}

int rsx_drawprep_worker_take(int worker_slot)
{
    if (!s_batch_active || !s_worker_exec_fn) return 0;
    if (worker_slot < 0 || worker_slot >= (int)DRAWPREP_MAX_SLOTS) return 0;
    LONG c;
    for (;;) {
        c = s_chunk_claim;
        if (c >= s_chunk_pub) return 0;
        if (InterlockedCompareExchange(&s_chunk_claim, c + 1, c) == c) break;
    }
    const uint64_t t0 = dp_qpc_now();
    const DrawPrepChunk ch = s_chunks[(uint32_t)c];
    for (uint32_t i = ch.lo; i < ch.hi; i++) {
        const DrawPrepSnap* snap = &s_snaps[i];
        const DrawPrepVFPlan* plan = &s_plans[snap->vf_plan_idx];
        s_worker_exec_fn(worker_slot, i, snap, plan, s_consts);
    }
    const uint64_t t1 = dp_qpc_now();
    if (worker_slot < (int)DRAWPREP_MAX_WORKERS) {
        s_wtime[worker_slot].busy_ticks += (t1 - t0);
    }
    InterlockedIncrement(&s_chunk_done);
    return 1;
}

void rsx_drawprep_note_worker_spin(int worker_slot, uint64_t ticks)
{
    if (worker_slot >= 0 && worker_slot < (int)DRAWPREP_MAX_WORKERS) {
        s_wtime[worker_slot].spin_ticks += ticks;
    }
}

void rsx_drawprep_note_fallback(int reason)
{
    if (__builtin_expect(s_dp_en < 0, 0)) dp_init_env();
    if (!s_dp_en || reason < 0 || reason >= DP_FB_COUNT) return;
    if (s_st.phase < 0) s_st.phase = g_ab_phase;
    s_st.fb[reason]++;
}

uint32_t rsx_drawprep_pending(void)
{
    return s_nsnaps;
}

int rsx_drawprep_has_space(uint32_t need_const_floats)
{
    if (s_nsnaps + 1u >= DRAWPREP_MAX_SNAPS) return 0;
    if (s_nplans + 1u >= DRAWPREP_MAX_VFPLANS) return 0;
    if (s_const_used + need_const_floats > DRAWPREP_CONST_FLOATS) return 0;
    return 1;
}

uint32_t rsx_drawprep_intern_vfplan(const DrawPrepVFPlan* plan)
{
    if (s_nplans > 0 && memcmp(&s_plans[s_nplans - 1u], plan, sizeof(*plan)) == 0) {
        return s_nplans - 1u;
    }
    uint32_t idx = s_nplans++;
    s_plans[idx] = *plan;
    s_st.snap_bytes += sizeof(DrawPrepVFPlan);
    return idx;
}

float* rsx_drawprep_alloc_consts(uint32_t nfloats, uint32_t* out_off)
{
    uint32_t off = s_const_used;
    s_const_used += nfloats;
    if (out_off) *out_off = off;
    return s_consts + off;
}

DrawPrepSnap* rsx_drawprep_push_begin(void)
{
    return &s_snaps[s_nsnaps];
}

const DrawPrepSnap* rsx_drawprep_snap_at(uint32_t idx)
{
    return (s_snaps && idx < DRAWPREP_MAX_SNAPS) ? &s_snaps[idx] : NULL;
}

const DrawPrepVFPlan* rsx_drawprep_plan_at(uint32_t idx)
{
    return (s_plans && idx < DRAWPREP_MAX_VFPLANS) ? &s_plans[idx] : NULL;
}

static void dp_publish_chunk(uint32_t lo, uint32_t hi, int wake)
{
    if (lo >= hi) return;
    if (!s_batch_active) {
        if (s_begin_batch_fn) s_begin_batch_fn();
        s_chunk_pub = 0;
        s_chunk_claim = 0;
        s_chunk_done = 0;
    }
    const uint32_t c = (uint32_t)s_chunk_pub;
    if (c < DRAWPREP_MAX_CHUNKS) {
        s_chunks[c].lo = lo;
        s_chunks[c].hi = hi;
#ifdef _WIN32
        MemoryBarrier();
#endif
        s_batch_active = 1;
        InterlockedIncrement(&s_chunk_pub);
        if (wake && s_wake_fn) s_wake_fn(1);
    }
}

void rsx_drawprep_push_commit(uint64_t emit_qpc_ticks, uint32_t extra_bytes, int full_cb, int merged)
{
    s_nsnaps++;
    if (!merged) s_nrecs++;
    s_st.snap_bytes += sizeof(DrawPrepSnap) + (uint64_t)extra_bytes;
    s_st.snap_ticks += emit_qpc_ticks;
    if (full_cb) s_st.full_cb++;

    /* Step 2c: streaming chunk dispatch as snapshots cross multiples of DRAWPREP_CHUNK_SIZE. */
    if (s_dp_threads > 0 && s_worker_exec_fn && s_merge_fn &&
        (s_nsnaps - s_pub_snaps) >= DRAWPREP_CHUNK_SIZE) {
        dp_publish_chunk(s_pub_snaps, s_nsnaps, 1);
        s_pub_snaps = s_nsnaps;
    }
}

void* rsx_drawprep_chk_slot(uint32_t snap_idx, size_t rec_bytes)
{
    if (!s_chk_recs || s_chk_rec_stride < rec_bytes) {
        free(s_chk_recs);
        s_chk_rec_stride = rec_bytes;
        s_chk_recs = (uint8_t*)calloc(DRAWPREP_MAX_SNAPS, s_chk_rec_stride);
    }
    if (!s_chk_recs || snap_idx >= DRAWPREP_MAX_SNAPS) return NULL;
    return s_chk_recs + (size_t)snap_idx * s_chk_rec_stride;
}

static uint32_t dp_compute_median(const DrawPrepStats* st)
{
    if (!st->drains) return 0;
    uint64_t half = (st->drains + 1u) / 2u;
    uint64_t acc = 0;
    for (uint32_t i = 0; i <= DP_MED_MAX; i++) {
        acc += st->exact_hist[i];
        if (acc >= half) return i;
    }
    return DP_MED_MAX;
}

static void dp_harvest_worker_time(void)
{
    for (uint32_t w = 0; w < DRAWPREP_MAX_WORKERS; w++) {
        const uint64_t b = s_wtime[w].busy_ticks;
        const uint64_t s = s_wtime[w].spin_ticks;
        s_st.worker_busy_ticks += (b - s_wtime[w].last_busy);
        s_st.worker_spin_ticks += (s - s_wtime[w].last_spin);
        s_wtime[w].last_busy = b;
        s_wtime[w].last_spin = s;
    }
}

static void dp_flush_stats(int next_phase)
{
    dp_harvest_worker_time();
    if (s_st.phase >= 0 && s_st.frames > 0 && dp_telem_on()) {
        const uint32_t med = dp_compute_median(&s_st);
        const double snap_ms = (double)s_st.snap_ticks * s_qpc_to_ms;
        const double drain_wait_ms = (double)s_st.drain_wait_ticks * s_qpc_to_ms;
        const double merge_ms = (double)s_st.merge_ticks * s_qpc_to_ms;
        const double worker_busy_ms = (double)s_st.worker_busy_ticks * s_qpc_to_ms;
        const double worker_spin_ms = (double)s_st.worker_spin_ticks * s_qpc_to_ms;
        fprintf(stderr,
                "[DRAWPREP_MT] phase=%d frames=%llu drains=%llu draws=%llu min_batch_draws=%llu "
                "b1=%llu b2_7=%llu b8_15=%llu b16_63=%llu b64p=%llu median=%u "
                "dw1=%llu dw2_7=%llu dw8_15=%llu dw16_63=%llu dw64p=%llu "
                "dr_sync=%llu dr_merge=%llu dr_arrays=%llu dr_clear=%llu dr_split=%llu dr_cap=%llu dr_phase=%llu dr_other=%llu "
                "snap_bytes=%llu full_cb=%llu snap_ms=%.6f "
                "drain_wait_ms=%.6f merge_ms=%.6f worker_busy_ms=%.6f worker_spin_ms=%.6f dup_miss=%llu "
                "fb_imm=%llu fb_prim=%llu fb_vf=%llu fb_merge=%llu fb_cap=%llu fb_inact=%llu fb_arrays=%llu\n",
                s_st.phase,
                (unsigned long long)s_st.frames,
                (unsigned long long)s_st.drains,
                (unsigned long long)s_st.draws,
                (unsigned long long)s_st.min_batch_draws,
                (unsigned long long)s_st.b1,
                (unsigned long long)s_st.b2_7,
                (unsigned long long)s_st.b8_15,
                (unsigned long long)s_st.b16_63,
                (unsigned long long)s_st.b64p,
                med,
                (unsigned long long)s_st.dw1,
                (unsigned long long)s_st.dw2_7,
                (unsigned long long)s_st.dw8_15,
                (unsigned long long)s_st.dw16_63,
                (unsigned long long)s_st.dw64p,
                (unsigned long long)s_st.dr_cause[DP_DR_SYNC],
                (unsigned long long)s_st.dr_cause[DP_DR_MERGE],
                (unsigned long long)s_st.dr_cause[DP_DR_ARRAYS],
                (unsigned long long)s_st.dr_cause[DP_DR_CLEAR],
                (unsigned long long)s_st.dr_cause[DP_DR_SPLIT],
                (unsigned long long)s_st.dr_cause[DP_DR_CAP],
                (unsigned long long)s_st.dr_cause[DP_DR_PHASE],
                (unsigned long long)s_st.dr_cause[DP_DR_OTHER],
                (unsigned long long)s_st.snap_bytes,
                (unsigned long long)s_st.full_cb,
                snap_ms,
                drain_wait_ms,
                merge_ms,
                worker_busy_ms,
                worker_spin_ms,
                (unsigned long long)s_st.dup_miss,
                (unsigned long long)s_st.fb[DP_FB_IMM],
                (unsigned long long)s_st.fb[DP_FB_PRIM],
                (unsigned long long)s_st.fb[DP_FB_VF],
                (unsigned long long)s_st.fb[DP_FB_MERGE],
                (unsigned long long)s_st.fb[DP_FB_CAP],
                (unsigned long long)s_st.fb[DP_FB_INACTIVE],
                (unsigned long long)s_st.fb[DP_FB_ARRAYS]);
    }
    memset(&s_st, 0, sizeof(s_st));
    s_st.phase = next_phase;
}

void rsx_drawprep_drain_ex(int cause)
{
    if (s_in_drain || !s_nsnaps) return;

    const uint32_t n = s_nsnaps;
    const uint32_t nrec = s_nrecs ? s_nrecs : 1u;
    const uint32_t pub = s_pub_snaps;
    s_nsnaps = 0;
    s_nrecs = 0;
    s_pub_snaps = 0;
    s_in_drain = 1;

    const int cur_phase = g_ab_phase;
    if (s_st.phase < 0) s_st.phase = cur_phase;
    else if (s_st.phase != cur_phase) dp_flush_stats(cur_phase);

    s_st.drains++;
    s_st.draws += nrec;
    if (cause >= 0 && cause < DP_DR_COUNT) s_st.dr_cause[cause]++;
    if (nrec >= (uint32_t)s_dp_min_batch) s_st.min_batch_draws += nrec;
    if (nrec == 1u)       { s_st.b1++;     s_st.dw1     += nrec; }
    else if (nrec <= 7u)  { s_st.b2_7++;   s_st.dw2_7   += nrec; }
    else if (nrec <= 15u) { s_st.b8_15++;  s_st.dw8_15  += nrec; }
    else if (nrec <= 63u) { s_st.b16_63++; s_st.dw16_63 += nrec; }
    else                  { s_st.b64p++;   s_st.dw64p   += nrec; }
    s_st.exact_hist[nrec < DP_MED_MAX ? nrec : DP_MED_MAX]++;

    if (s_dp_threads > 0 && s_worker_exec_fn && s_merge_fn &&
        (pub > 0 || n >= (uint32_t)s_dp_min_batch)) {
        /* Publish any trailing snapshots not yet dispatched in 16-draw chunks. */
        if (pub < n) {
            uint32_t cur = pub;
            while (cur < n) {
                uint32_t hi = cur + DRAWPREP_CHUNK_SIZE;
                if (hi > n) hi = n;
                dp_publish_chunk(cur, hi, 0);
                cur = hi;
            }
            if (s_wake_fn) {
                LONG avail = s_chunk_pub - s_chunk_claim;
                if (avail > 0) s_wake_fn(avail > s_dp_threads ? s_dp_threads : (int)avail);
            }
        }
        /* FIFO thread helps execute remaining unclaimed chunks (slot DRAWPREP_MAX_WORKERS). */
        while (rsx_drawprep_worker_take((int)DRAWPREP_MAX_WORKERS)) {}

        /* Wait for in-flight worker chunks to finish. */
        if (s_chunk_done < s_chunk_pub) {
            const uint64_t tw0 = dp_qpc_now();
            while (s_chunk_done < s_chunk_pub) {
#ifdef _WIN32
                YieldProcessor();
#endif
            }
            s_st.drain_wait_ticks += (dp_qpc_now() - tw0);
        }
#ifdef _WIN32
        MemoryBarrier();
#endif
        s_batch_active = 0;
        s_chunk_pub = 0;
        s_chunk_claim = 0;
        s_chunk_done = 0;

        /* Ordered merge pass + post-drain sampler table binding on FIFO thread. */
        const uint64_t tm0 = dp_qpc_now();
        uint64_t dup_miss = 0;
        s_merge_fn(n, &dup_miss);
        s_st.merge_ticks += (dp_qpc_now() - tm0);
        s_st.dup_miss += dup_miss;

        if (s_dp_check && s_check_fn) {
            for (uint32_t i = 0; i < n; i++) {
                if (s_snaps[i].chk_valid) s_check_fn(&s_snaps[i], i);
            }
        }
    } else {
        /* Step 2b single-thread split (or small batch < min_batch with no published chunks). */
        for (uint32_t i = 0; i < n; i++) {
            const DrawPrepSnap* snap = &s_snaps[i];
            const DrawPrepVFPlan* plan = &s_plans[snap->vf_plan_idx];
            s_exec_fn(snap, plan, s_consts);
            if (s_dp_check && snap->chk_valid && s_check_fn) {
                s_check_fn(snap, i);
            }
        }
    }

    s_nplans = 0;
    s_const_used = 0;
    s_in_drain = 0;
}

void rsx_drawprep_end_frame(void)
{
    if (__builtin_expect(s_dp_en < 0, 0)) dp_init_env();
    if (!s_dp_en) return;
    if (s_nsnaps) rsx_drawprep_drain();

    const int cur_phase = g_ab_phase;
    if (s_st.phase < 0) s_st.phase = cur_phase;
    else if (s_st.phase != cur_phase) dp_flush_stats(cur_phase);

    if (s_dp_phase < 0 || (cur_phase & 1) == s_dp_phase) {
        s_st.frames++;
        if (s_st.frames >= 600u) dp_flush_stats(cur_phase);
    }
}
