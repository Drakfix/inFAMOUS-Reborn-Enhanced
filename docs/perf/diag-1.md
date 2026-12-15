# Diagnostic D1: Main-Thread Task-Wait Decomposition (`TWDECOMP`)

**Capture:** `infamous-recomp/bench-runs/20261215-155930-w3q5yi2s.zip` (`Bench inFamous.cmd --diag`, two runs, 305 s and 309 s, `LOD_CLASS_SCALE=1.5`, instruments ON in Phase 1 only).  
**Analyzer:** `python -I tools/bench_analyze.py bench-1.err.log bench-2.err.log`

---

## 1. Accounting and Overhead Checks

| Check | Run 1 | Run 2 | Pooled | Threshold / Status |
|---|---:|---:|---:|---|
| `RFBOUND Task-wait (all)` (Phase 1, ON) | 7.10 ms | 7.66 ms | 7.38 ms | Independent reference |
| `TWDECOMP total` / `accounted` (Phase 1) | 7.11 ms | 7.66 ms | 7.38 ms | Plumbing matches `tw(all)` by construction (residual time lands in `other`); real classified coverage is **88.9%** (`6.56 / 7.38 ms`, with `0.82 ms` / `11.1%` in `other`) |
| `TWDECOMP` classified (`w2+w6+w9`) coverage | 94.1% | 83.9% | 88.9% | Separate `other` / `nonmain` / `unknown` tracked |
| `RFBOUND Task-wait (all)` OFF vs ON | 7.18 vs 7.10 ms | 7.70 vs 7.66 ms | 7.44 vs 7.38 ms | **-0.06 ms** (`TWDECOMP` overhead negligible) |
| Combined `--diag` paired FPS delta (ON vs OFF) | -4.156 FPS (-7.57%) | -4.257 FPS (-7.96%) | -4.207 FPS (-7.77%) | **> 3% combined cost** (driven by `FIFOPROF`, not `TWDECOMP`) |
| Audio health / CHECK mismatches | Within tolerance / 0 | Within tolerance / 0 | Within tolerance / 0 | **PASS** (0 underrun pads) |

Although the combined `--diag` run exceeded the 3% instrumentation cost threshold (+7.77% FPS cost), `RFBOUND Task-wait (all)` barely moved between Phase 0 (7.44 ms) and Phase 1 (7.38 ms, -0.06 ms). The combined overhead came from `FIFOPROF` QPC scopes inside the FIFO walk (+1.56 ms fence wait; see `diag-3.md`), so the `TWDECOMP` split itself is not distorted by instrumentation overhead.

---

## 2. Analyzer Breakdown (`[TWDECOMP]`, Phase 1)

| Metric (ms/frame) | Run 1 | Run 2 | Pooled | Share of workload | Share of classified (6.56 ms) |
|---|---:|---:|---:|---:|---:|
| **`w2` exec** | 1.64 | 1.67 | **1.65** | 45.6% | 25.2% |
| **`w2` pickup** | 0.02 | 0.00 | **0.01** | 0.3% | 0.2% |
| **`w2` idle-poll** | 1.95 | 1.97 | **1.96** | 54.1% | 29.9% |
| **`w2` subtotal** | 3.61 | 3.64 | **3.62** | 100.0% | 55.2% |
| **`w6` exec** | 2.28 | 2.02 | **2.15** | 97.3% | 32.8% |
| **`w6` pickup** | 0.06 | 0.06 | **0.06** | 2.7% | 0.9% |
| **`w6` idle-poll** | 0.00 | 0.00 | **0.00** | 0.0% | 0.0% |
| **`w6` subtotal** | 2.34 | 2.08 | **2.21** | 100.0% | 33.7% |
| **`w9` exec** | 0.74 | 0.70 | **0.72** | 100.0% | 11.0% |
| **`w9` pickup** | 0.00 | 0.00 | **0.00** | 0.0% | 0.0% |
| **`w9` idle-poll** | 0.00 | 0.00 | **0.00** | 0.0% | 0.0% |
| **`w9` subtotal** | 0.74 | 0.70 | **0.72** | 100.0% | 11.0% |
| **Classified (`w2+w6+w9`)** | **6.69** | **6.43** | **6.56** | — | **100.0%** |
| Other main-thread waits | 0.42 | 1.23 | 0.82 | — | — |
| Non-main / unknown | 0.00 | 0.00 | 0.00 | — | — |
| **Total accounted** | **7.11** | **7.66** | **7.38** | — | — |

### Aggregate Exec vs. Scheduling Split (Classified `w2 + w6 + w9`)

| Category | Pooled (ms/frame) | Share of classified (6.56 ms) |
|---|---:|---:|
| **(a) SPU execution (`exec`)** | **4.52 ms** | **68.9%** |
| **(b) Wake/pickup latency (`pickup`)** | **0.07 ms** | **1.1%** |
| **(c) Idle polling (`idle`)** | **1.96 ms** | **29.9%** |
| **(b) + (c) Scheduling total** | **2.03 ms** | **31.0%** |

---

## 3. Interpretation

1. **SPU execution dominates overall (68.9%) and completely dominates `w6` (97.3%) and `w9` (100%).** Wake/pickup latency is almost zero across all three workloads (`0.06 ms` on `w6`, `0.01 ms` on `w2`, `0.00 ms` on `w9`). The existing `SPURS_PAR_KICK=1`, `SPURS_HOT_WIDS=2,6,9`, and `SPURS_HOT_POLL_US=40` tuning is already waking lanes promptly.
2. **`w2` (hidden BatchJobList wait) has a substantial 1.96 ms idle-poll component (54.1% of `w2`, 29.9% of classified waits).** Unlike `w6` and `w9`, the main thread spends nearly 2 ms/frame polling `w2` while no `w2` lane is running and no `w2` guest tickets are queued. It is the largest single scheduling item in the capture and remains a real Phase 4 scheduling candidate alongside `w6` compute, even though aggregate scheduling `(b)+(c)` is 31.0% (< 50%).
3. **Scripted route vs. manual dense-street reference (transfer gap):** This scripted capture ran at ~9,640 draws/frame and 7.38 ms `tw(all)` (54.12 FPS OFF), whereas the manual dense-street reference measured 39.66 FPS and **10.1 ms `tw(all)`**. The extra **~2.7 ms** of task-wait on the dense street was not decomposed here and cannot be assumed to have the same exec/idle mix.
4. **Provisional decision for Phase 4:** Choose **Path B — SPU compute** (`spu_regions` codegen for the 3 hot `w6` job modules + missing indirect entries for ovl 203/209) **provisionally**, while keeping `w2` idle-poll (`1.96 ms`) as a real scheduling candidate. Confirm or revise this choice with one manual dense-street `--diag` run before Phase 4 starts (Phase 2d).
   - **Estimated main-path removal:** ~0.7–1.2 ms on the scripted route (or ~1.5–2.5 ms if `w6` scales similarly on the 10.1 ms manual reference) from `w6` compute; up to ~3.0–3.5 ms total if `w2` idle-poll is also reduced.
   - **Expected FPS alone vs. combined with Phase 2:** Because the main path (~16.5 ms scripted / ~23.0 ms manual ref) and FIFO walk (~17.0 ms scripted / 23.9 ms manual ref) are balanced, main-path work alone is capped at **~+2% to +5%** (~39.7 → ~41.8 FPS on manual ref; ~54.1 → ~56–57 FPS on scripted ref) until Phase 2 shrinks the FIFO walk. Combined with Phase 2 (FIFO walk < 12 ms), removing 2.0–3.5 ms from the main path drops manual-reference frame time from 25.2 ms to ~19.5–21.0 ms (**~48–51 FPS**).
