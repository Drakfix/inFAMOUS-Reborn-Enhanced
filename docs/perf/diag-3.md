# Diagnostic D3: FIFO Thread Self-Time Breakdown (`FIFOPROF`)

**Capture:** `infamous-recomp/bench-runs/20261215-155930-w3q5yi2s.zip` (`Bench inFamous.cmd --diag`, two runs, 305 s and 309 s, `LOD_CLASS_SCALE=1.5`, instruments ON in Phase 1 only).  
**Analyzer:** `python -I tools/bench_analyze.py bench-1.err.log bench-2.err.log`

---

## 1. Accounting and Overhead Checks

| Check | Run 1 | Run 2 | Pooled | Threshold / Status |
|---|---:|---:|---:|---|
| `RFBOUND3 FIFO walk` (Phase 1, ms/drained put) | 19.20 ms | 19.49 ms | 19.35 ms | Independent reference |
| `FIFOPROF known` (Phase 1, ms/drained put) | 19.20 ms | 19.49 ms | 19.35 ms | Plumbing matches `RFBOUND3` by construction (unscoped time lands in `other`); real scoped coverage is **93.9%** (`other` = **6.1%**) |
| `RFBOUND3 FIFO walk` (Phase 1, ms/world frame) | 19.27 ms | 19.56 ms | 19.41 ms | Independent reference |
| `FIFOPROF known` (Phase 1, ms/world frame, norm.) | 19.27 ms | 19.56 ms | 19.41 ms | Plumbing matches `RFBOUND3` by construction (`other` = **6.1%**) |
| `RFBOUND3 FIFO walk` (Phase 0 OFF, clean 1.00 put/f) | 17.03 ms | *see note* | *see note* | Run 1 OFF vs ON delta: **+2.24 ms (+13.2%)** |
| `RFBOUND Fence while FIFO walks` OFF vs ON | 2.17 vs 3.77 ms | 1.69 vs 3.20 ms | 1.93 vs 3.49 ms | **+1.56 ms** |
| Combined `--diag` paired FPS delta (ON vs OFF) | -4.156 FPS (-7.57%) | -4.257 FPS (-7.96%) | -4.207 FPS (-7.77%) | **> 3% cost — discount `FIFOPROF` timings** |

> [!NOTE]
> **Run 2 Phase 0 put-count artifact:** In `bench-2.err.log`, phase 12 (the initial world-load transition window) logged `340.37 puts drained/frame` (`102,110` tiny puts over 300 frames, `0.57 ms/put`), pulling Run 2 Phase 0's average to `17.95 puts/frame` (`26.45 ms/world frame`). Every subsequent Phase 0 gameplay window in Run 2 (phases 14, 16, 18, 20, 22...) ran at `1.00 puts/frame` and `~17.8–19.3 ms/put`. Run 1 Phase 0 (`17.03 ms/world frame`, `1.00 puts/frame`) and the uninstrumented `--lod 1.5` run (`17.34 ms/world frame`, `1.00 puts/frame`) give the clean uninstrumented FIFO walk baseline (~17.0–17.3 ms).

**Instrumentation overhead discount:** The +7.77% FPS cost in `--diag` comes almost entirely from `RSX_FIFO_SCOPE` QPC calls inside the FIFO walk (+2.24 ms/frame on Run 1 across ~9,650 draws ≈ 230 ns/draw). Note that QPC cost is **per scope entry/exit, not proportional to category duration**, so a proportional discount may overstate categories entered many times per draw with small scopes (`vertex`, `constants`, `record`, `pipeline`, `texture`) relative to `method`. All Phase 2 projections below scale raw `FIFOPROF` ms back to the uninstrumented FIFO walk (`17.2 ms` on the scripted route; `23.9 ms` on the manual dense-street reference) as an upper-bound estimate.

---

## 2. Analyzer Breakdown (`[FIFOPROF]`, Phase 1)

| Category | Run 1 (ms/put) | Run 2 (ms/put) | Pooled (ms/put) | Pooled (ms/frame, norm.) | Share of walk | Discounted (~17.2 ms) | Sequential vs. Parallelizable |
|---|---:|---:|---:|---:|---:|---:|---|
| **`vertex`** | 6.89 | 6.92 | **6.91** | 6.93 | **35.7%** | ~6.14 ms | **Parallelizable with shared-state design** (`vc_lookup` shared vertex cache, vertex/index upload buffer, `vib_build`, XXH3 — see `PERF_PLAN.md` §5.2) |
| **`method`** | 4.25 | 4.28 | **4.27** | 4.28 | **22.1%** | ~3.80 ms | **Sequential** (FIFO method decode & RSX register state tracking) |
| **`record`** | 2.98 | 3.06 | **3.02** | 3.03 | **15.6%** | ~2.68 ms | **Parallelizable** (write `D3D12DrawRecord` into pre-allocated index slot) |
| **`constants`** | 2.81 | 2.91 | **2.86** | 2.87 | **14.8%** | ~2.55 ms | **Parallelizable** (`vp_record_cb` constant staging from state snapshot) |
| **`other`** | 1.15 | 1.24 | **1.19** | 1.20 | **6.1%** | ~1.05 ms | **Sequential** (semaphore spins, sync, drain bookkeeping) |
| **`pipeline`** | 0.70 | 0.71 | **0.70** | 0.70 | **3.6%** | ~0.62 ms | **Sequential / read-only** (PSO/SRV prep; small enough to keep sequential) |
| **`texture`** | 0.42 | 0.38 | **0.40** | 0.40 | **2.1%** | ~0.36 ms | **Sequential** (texture bind state tracking) |
| **Total (`known`)** | **19.20** | **19.49** | **19.35** | **19.41** | **100.0%** | **~17.20 ms** | — |

### Roadmap `[PROF-FN]` Cross-Check
The roadmap's `39.4%` (`d3d12_draw_indexed_one`) and `14.9%` (`vp_record_cb`) figures came from `[PROF-FN]` host-instruction samples on the FIFO thread, which are **sampled self time** (non-overlapping). `FIFOPROF` confirms `constants` (`vp_record_cb`) at **14.8%** and `vertex + record` at **51.3%** (where `d3d12_draw_indexed_one` plus its vertex/index helpers live).

---

## 3. Parallelizable Share and Phase 2 Projection

- **Must stay sequential (1 thread):** `method` (22.1%) + `other` (6.1%) + `pipeline` (3.6%) + `texture` (2.1%) = **33.9%** of FIFO walk. These depend on per-draw sequential RSX register/method state or sync points.
- **Can move to worker threads (requires explicit shared-state handling — not pure read-only):**
  - `vertex` (`35.7%`) touches shared state: `vc_lookup` (the shared vertex cache) and the vertex/index upload buffer. `constants` (`14.8%`) touches the VP cache and constant staging ring. Per `PERF_PLAN.md` Section 5 item 2, shared caches need read-mostly lookups with per-worker insert queues merged at the frame boundary, or striped locks, with contention measured and kept under `1 ms/frame` (detailed in `docs/perf/phase2-design.md` before coding).
  - **Full target (`vertex` + `constants` + `record`):** **66.1%** of FIFO walk (`12.79 / 19.35 ms` raw; `~11.37 ms` scaled on this route; `~15.80 ms` scaled to the 23.9 ms manual reference).
  - **Conservative target (`vertex` + `constants` only):** **50.5%** of FIFO walk (`9.77 / 19.35 ms` raw). Even this conservative share (and after accounting for per-scope QPC skew) justifies Phase 2.
- **Resulting FIFO walk with `N = 3` workers (`DRAWPREP_THREADS=3`, allowing ~15% snapshot/merge overhead):**
  - **Full-share case (66.1% parallelizable):**
    - **Scripted route (17.2 ms uninstrumented):** `5.8 ms` sequential + `11.4 / 3 × 1.15 ≈ 4.4 ms` parallel = **~10.2 ms/frame** (below the 12 ms target).
    - **Manual reference (23.9 ms uninstrumented):** `8.1 ms` sequential + `15.8 / 3 × 1.15 ≈ 6.1 ms` parallel = **~14.2 ms/frame** (or **~12.6 ms** at `N = 4`).
  - **Conservative case (50.5% parallelizable, `vertex + constants` only):**
    - **Scripted route (17.2 ms uninstrumented):** `8.5 ms` sequential + `8.7 / 3 × 1.15 ≈ 3.3 ms` parallel = **~11.8 ms/frame**.
    - **Manual reference (23.9 ms uninstrumented):** `11.8 ms` sequential + `12.1 / 3 × 1.15 ≈ 4.6 ms` parallel = **~16.4 ms/frame**.
  - The conservative manual case misses `PERF_PLAN.md`'s `< 12 ms` target, but at `~16.4 ms` it is still well below the `~23 ms` main path — the FIFO wall still goes away, so the Phase 2 decision stands.
- **Effect on fence wait and FPS:**
  - Removes virtually all of the observed `1.54–1.95 ms` (scripted route) / `2.0 ms` (manual reference) main-thread fence wait, giving up to **~+8% standalone FPS on the manual reference** (and **~+9% on the scripted route**, above the noise margin: 39.7 → ~43 FPS on manual reference; 53.6 → ~58 FPS on scripted route).
  - More importantly, dropping FIFO walk from 23.9 ms to ~14.2–16.4 ms **removes the FIFO wall** so Phase 4 main-path gains can actually show up in FPS.
- **Decision:** **Proceed with Phase 2 (parallel draw prep).**
