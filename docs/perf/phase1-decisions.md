# Phase 1 Decision Table (Pending User Approval)

**Branch:** `perf/1-diag`  
**Captures:**
- `--diag` (2 runs, 305 s / 309 s): `infamous-recomp/bench-runs/20261215-155930-w3q5yi2s.zip`
- `--lod 1.0` (1 run, 305 s): `infamous-recomp/bench-runs/20261215-161215-zpafdcx_.zip`
- `--lod 1.25` (1 run, 307 s): `infamous-recomp/bench-runs/20261215-161726-icbyyawv.zip`
- `--lod 1.5` (1 run, 306 s): `infamous-recomp/bench-runs/20261215-162239-md2wy8td.zip`

**Reports:** [diag-1.md](diag-1.md) · [diag-2.md](diag-2.md) · [diag-3.md](diag-3.md) · [diag-4.md](diag-4.md)

---

## Reference & Accounting Summary

- **Scripted-route reference (`tools/auto_route.py`, `LOD_CLASS_SCALE=1.5`, instruments OFF):** **53.56–54.12 FPS**, **52.5–58.7% FIFO-walk**, frame **18.44–18.67 ms**, fence **1.54–1.95 ms**, main path **~16.5–17.1 ms**, FIFO walk **17.03–17.34 ms**, render exec **8.94–9.06 ms**, task-wait **7.44–7.49 ms**, **9,381–9,653 draws/frame**. The manual dense-street reference (`39.66 FPS`, `57.0%` FIFO-walk, `25.2 ms` frame, `23.9 ms` FIFO walk, `~23 ms` main path, `16.55 ms` rf exec, `10.1 ms` task-wait) was **not** run in Phase 1; compare scripted runs only against the scripted-route reference.
- **Instrument accounting & coverage:** Both `[TWDECOMP]` (`7.38 vs 7.38 ms`) and `[FIFOPROF]` (`19.35 vs 19.35 ms/put`) sum to their independent totals by construction because unattributed/unscoped time lands in `other`; this confirms the plumbing works rather than providing an independent failure check. The real attributed coverage is **88.9%** of task-wait classified into `w2`/`w6`/`w9` (`11.1%` / `0.82 ms` in `other`) and **93.9%** of FIFO walk attributed to named scopes (`6.1%` / `1.19 ms` in `other`).
- **Instrument overhead:** `--diag` measured **-4.207 FPS (-7.77%, 95% CI [-5.900, -2.513] FPS)**, exceeding the 3% threshold. `TWDECOMP` (-0.06 ms) and `TEXCHURN` (-0.11 ms) had negligible cost; almost all overhead was `FIFOPROF` QPC scopes inside the FIFO walk (+2.24 ms/frame on Run 1 clean 1.00-put windows, +1.56 ms fence wait). Because QPC cost is per scope rather than proportional, proportional discounting may overstate categories with many small scopes (`vertex`, `constants`, `record`) relative to `method`.
- **Audio health / CHECK:** All four captures passed audio health within tolerance (0 underrun pads across all runs) and 0 CHECK mismatches.

---

## Decision Table (`PERF_PLAN.md` Section 4)

| Diagnostic question | Evidence recorded | Decision |
|---|---|---|
| **D1 first:** What accounts for the 10.1 ms task-wait? | On the scripted `--diag` route (`tw(all) = 7.38 ms`, `6.56 ms` classified = 88.9% coverage, `0.82 ms` in `other`): **SPU execution = 4.52 ms (68.9%)**, **pickup latency = 0.07 ms (1.1%)**, **idle-poll = 1.96 ms (29.9%)**. Per workload: **`w6` is 97.3% exec** (`2.15 ms` exec / `0.06 ms` pickup / `0.00 ms` idle); **`w9` is 100% exec** (`0.72 ms`); **`w2` is 45.6% exec / 54.1% idle-poll** (`1.65 ms` exec / `0.01 ms` pickup / `1.96 ms` idle). The extra ~2.7 ms on the manual dense-street reference (`10.1 ms`) was not decomposed. | **Provisional: choose Phase 4 Path B (SPU codegen: `spu_regions` for the 3 hot `w6` job modules + ovl 203/209 indirect entries)**, while keeping **`w2` idle-poll (`1.96 ms`, largest single scheduling item) as a real scheduling candidate**. Confirm or revise with one manual dense-street `--diag` run before Phase 4 starts (Phase 2d). **Estimated removal:** ~0.7–1.2 ms scripted (~1.5–2.5 ms if `w6` scales similarly on manual ref; up to ~3.0–3.5 ms if `w2` idle-poll is also trimmed). **Expected FPS:** alone, capped at **~+2% to +5%** (~39.7 → ~41.8 FPS on manual ref) because the 23.9 ms FIFO walk limits the frame; **combined with Phase 2**, drops manual-ref frame time from 25.2 ms to ~19.5–21.0 ms (**~48–51 FPS**). |
| **D2:** Why did texture write-watch miss? | `TEXCHURN` measured **781.84 hashed/frame**: **777.38 unchanged (99.43%)**, only **2.15 changed (0.27%)** and **2.30 fresh (0.29%)**. Eligible unchanged upper bound is **774.51/frame (99.06%)**, yet old `TEX_WW` conditions passed only **17.37/frame (2.22%)** with `stale_epoch = 4.66/frame`. Causes are bookkeeping/tracker sharing: `064f6c4` shared `VC_WW`'s 1 MB chunks (tripling polled memory to 225 MB) and suffered async epoch lag on `s_ww_done == s_ww_epoch`. | **Choose "fix write-watch" (`TEX_WW`: texture-only ranges, its own epoch, `TEX_WW_CHECK=1` at 0 mismatches)** in Phase 3A, per `PERF_PLAN.md` §4 (most textures unchanged and causes are fixable bookkeeping). **Fallback:** VEH page-guard (`vm_watch.c`) only if `TEX_WW_CHECK=1` shows misses caused by textures sharing pages with constantly written data. |
| **D3:** How much FIFO self time can move to workers? | `FIFOPROF` (`19.35 ms/put`, `other` = 6.1%, scaled to `17.2 ms` uninstrumented scripted / `23.9 ms` manual ref): **candidate parallelizable (`vertex` 35.7% + `constants` 14.8% + `record` 15.6%) = 66.1%** (`50.5%` conservative without `record`); **sequential (`method` 22.1% + `other` 6.1% + `pipeline` 3.6% + `texture` 2.1%) = 33.9%**. Note: `vertex` touches shared state (`vc_lookup` cache + vertex/index upload buffer; see `PERF_PLAN.md` §5.2), and per-scope QPC overhead may overstate small-scope categories. With `N = 3` workers (+15% overhead), FIFO walk projects to **~10.2 ms/frame** (scripted) / **~14.2 ms/frame** (manual ref; ~12.6 ms at `N = 4`). | **Recommend Phase 2 (parallel draw prep).** Even the 50.5% conservative share justifies it. Standalone gain removes the observed `1.54–2.0 ms` fence wait (up to **~+8% manual / +9% scripted**, clearing the noise margin), and **Phase 2 is mandatory** to break the 23.9 ms FIFO wall so Phase 4 main-path gains can take effect. |
| **D4:** How does draw distance shift the bottleneck? | Separate single-run scripted captures: **`1.0`** = 8,459 draws, 14.39 ms FIFO, 6.67 ms rf exec, 7.44 ms tw, **59.55 FPS** (16.1% FIFO-walk); **`1.25`** = 8,694 draws, 14.95 ms FIFO, 7.17 ms rf exec, 7.54 ms tw, **58.62 FPS** (24.9% FIFO-walk); **`1.5`** = 9,381 draws, 17.34 ms FIFO, 8.94 ms rf exec, 7.49 ms tw, **53.56 FPS** (52.5% FIFO-walk). `1.0` vs. `1.25` (`0.93 FPS`) is within session-to-session noise; `1.25 -> 1.5` (`-5.06 FPS`) is clearly real. Slopes (`1.0 -> 1.5`): **~3.20 ms / 1k draws FIFO walk**, **~2.46 ms / 1k draws rf exec**, **~0.05 ms / 1k draws task-wait**. | **At `LOD 1.0–1.25`**, the game is 75–84% main-bound and already runs near 59–60 FPS (`1.25` is a strong fallback); Phase 4 helps directly here. **At `LOD 1.5`** (and heavy 13k–18k draw streets), FIFO walk scales past the main path and flips the bottleneck to FIFO-walk; keeping `1.5` at 50–60 FPS requires **Phase 2 -> Phase 3A -> Phase 4** in order. |

---

## Proposed Execution Order (After Approval)

1. **Phase 2 — FIFO parallel draw prep** (`perf/2-drawprep-mt`): design note (`docs/perf/phase2-design.md`) → single-thread split (`DRAWPREP_MT_CHECK=1`) → worker pool (`DRAWPREP_THREADS=3`) → manual-route confirmation + one manual dense-street `--diag` run to confirm D1 before Phase 4.
2. **Phase 3A — Fix texture write-watch** (`perf/3a-tex-ww`): texture-only ranges, dedicated write-watch epoch, `TEX_WW_CHECK=1` (0 mismatches); fall back to VEH (`vm_watch.c`) only if `TEX_WW_CHECK=1` reveals shared-page misses. (Phase 3B parallel command lists only if `rf exec` remains > 14 ms on heavy streets after 3A.)
3. **Phase 4 (provisional: Path B — SPU `w6` compute + `w2` idle-poll candidate):** confirm with the manual dense-street `--diag` run in Phase 2d before starting.
