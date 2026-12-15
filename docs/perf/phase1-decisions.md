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

- **New build / automated-route reference (`LOD_CLASS_SCALE=1.5`, instruments OFF):** **53.56–54.12 FPS**, **52.5–58.7% FIFO-walk**, frame **18.44–18.67 ms**, fence **1.54–1.95 ms**, main path **~16.5–17.1 ms**, FIFO walk **17.03–17.34 ms**, render exec **8.94–9.06 ms**, task-wait **7.44–7.49 ms**, **9,381–9,653 draws/frame**. This is higher FPS than the Phase 0 manual dense-street reference (`39.66 FPS`, `57.0%` FIFO-walk, `25.2 ms` frame, `23.9 ms` FIFO walk, `~23 ms` main path, `16.55 ms` rf exec, `10.1 ms` task-wait) because the automated rooftop-to-street sweep has fewer draws/frame (~9.5k vs. ~13k–16k+) and runs on the fresh installer build. **The pipeline balance is unchanged:** main path and FIFO walk remain within ~0.2–0.5 ms of each other at `LOD 1.5` (>50% FIFO-walk).
- **Instrument accounting:** Both `[TWDECOMP]` (`7.38 vs 7.38 ms`, 0.00% gap) and `[FIFOPROF]` (`19.35 vs 19.35 ms/put`, 0.00% gap) passed well inside the 5% tolerance.
- **Instrument overhead:** `--diag` measured **-4.207 FPS (-7.77%, 95% CI [-5.900, -2.513] FPS)**, exceeding the 3% threshold. `TWDECOMP` (-0.06 ms) and `TEXCHURN` (-0.11 ms) had negligible cost; almost all overhead was `FIFOPROF` QPC scopes inside the FIFO walk (+2.24 ms/frame on Run 1 clean 1.00-put windows, +1.56 ms fence wait). All D3 projections discount `FIFOPROF` timings back to uninstrumented FIFO walk.
- **Audio health / CHECK:** All four captures passed audio health within tolerance (0 underrun pads across all runs) and 0 CHECK mismatches.

---

## Decision Table (`PERF_PLAN.md` Section 4)

| Diagnostic question | Evidence recorded | Decision |
|---|---|---|
| **D1 first:** What accounts for the 10.1 ms task-wait? | On `--diag` (`tw(all) = 7.38 ms`, `6.56 ms` classified = 88.9% coverage): **SPU execution = 4.52 ms (68.9%)**, **pickup latency = 0.07 ms (1.1%)**, **idle-poll = 1.96 ms (29.9%)** (`other = 0.82 ms`). Per workload: **`w6` is 97.3% exec** (`2.15 ms` exec / `0.06 ms` pickup / `0.00 ms` idle); **`w9` is 100% exec** (`0.72 ms`); **`w2` is 45.6% exec / 54.1% idle-poll** (`1.65 ms` exec / `0.01 ms` pickup / `1.96 ms` idle). | **Choose Phase 4 Path B (SPU codegen: `spu_regions` for the 3 hot `w6` job modules + ovl 203/209 indirect entries)** because execution dominates overall (68.9% > 50%) and completely dominates `w6` (97.3%). Note `w2`'s `1.96 ms` idle-poll as a secondary follow-up if needed. **Estimated removal:** ~0.7–1.2 ms on this sweep (~1.5–2.5 ms scaled to the 10.1 ms Phase 0 reference; up to ~3.0–3.5 ms if `w2` idle-poll is also trimmed). **Expected FPS:** alone, capped at **~+2% to +5%** (~39.7 → ~41.8 FPS on Phase 0 ref) because the 23.9 ms FIFO walk limits the frame; **combined with Phase 2**, drops Phase 0 reference frame time from 25.2 ms to ~19.5–21.0 ms (**~48–51 FPS**). |
| **D2:** Why did texture write-watch miss? | `TEXCHURN` measured **781.84 hashed/frame**: **777.38 unchanged (99.43%)**, only **2.15 changed (0.27%)** and **2.30 fresh (0.29%)**. Eligible unchanged upper bound is **774.51/frame (99.06%)**, yet old `TEX_WW` conditions passed only **17.37/frame (2.22%)** with `stale_epoch = 4.66/frame`. Cause: sharing `VC_WW`'s 1 MB chunks missed non-vertex texture ranges (and tripling polled memory to 225 MB slowed async walks), while `s_ww_done == s_ww_epoch` suffered async epoch lag behind FIFO advances. | **Choose VEH page-guard (`vm_watch.c`, 4 KB page granularity, per-page dirty epoch) for texture ranges only** in Phase 3A. Avoids 1 MB chunk false-sharing, async poll epoch lag, and 225 MB `GetWriteWatch` polling overhead, while eliminating ~99% of redundant `TEXCS` hashes (~775/frame). Must wrap every host write into `vm_base` with `vm_note_write()` and verify 0 mismatches under `VM_WATCH_VERIFY=1`. |
| **D3:** How much FIFO self time can move to workers? | `FIFOPROF` (`19.35 ms/put`, 0.00% accounting gap; discounted to `17.2 ms` uninstrumented / `23.9 ms` Phase 0 ref): **parallelizable (`vertex` 35.7% + `constants` 14.8% + `record` 15.6%) = 66.1%** (`50.5%` conservative without `record`); **sequential (`method` 22.1% + `other` 6.1% + `pipeline` 3.6% + `texture` 2.1%) = 33.9%**. With `N = 3` workers (+15% overhead), FIFO walk drops to **~10.2 ms/frame** (automated sweep) / **~14.2 ms/frame** (Phase 0 ref; ~12.6 ms at `N = 4`). | **Recommend Phase 2 (parallel draw prep).** Standalone gain removes the observed `1.54–2.0 ms` fence wait (up to **~+8%**, clearing the ±3.5% noise margin: ~39.7 → ~43 FPS on Phase 0 ref; ~53.6 → ~58 FPS here), and **Phase 2 is mandatory** to break the 23.9 ms FIFO wall so Phase 4 main-path gains can take effect. |
| **D4:** How does draw distance shift the bottleneck? | Same automated route across LOD scales: **`1.0`** = 8,459 draws, 14.39 ms FIFO, 6.67 ms rf exec, 7.44 ms tw, **59.55 FPS** (16.1% FIFO-walk); **`1.25`** = 8,694 draws, 14.95 ms FIFO, 7.17 ms rf exec, 7.54 ms tw, **58.62 FPS** (24.9% FIFO-walk); **`1.5`** = 9,381 draws, 17.34 ms FIFO, 8.94 ms rf exec, 7.49 ms tw, **53.56 FPS** (52.5% FIFO-walk). Slopes (`1.0 -> 1.5`): **~3.20 ms / 1k draws on FIFO walk**, **~2.46 ms / 1k draws on rf exec**, **~0.05 ms / 1k draws on task-wait**. | **At `LOD 1.0–1.25`**, the game is 75–84% main-bound and already runs near 59–60 FPS (`1.25` is a strong zero-effort fallback); Phase 4 helps directly here. **At `LOD 1.5`** (and heavy 13k–18k draw streets), FIFO walk scales past the main path and flips the bottleneck to FIFO-walk; keeping `1.5` at 50–60 FPS requires **Phase 2 -> Phase 3A -> Phase 4 Path B** in order. |

---

## Proposed Execution Order (After Approval)

1. **Phase 2 — FIFO parallel draw prep** (`perf/2-drawprep-mt`): split sequential decode (`method`/`texture`/`pipeline`) from parallel prep (`vertex` + `constants` + `record`, `DRAWPREP_THREADS=3`, `DRAWPREP_MT_CHECK=1`). Target: FIFO walk < 12–14 ms, removing the FIFO wall.
2. **Phase 3A — VEH texture page-guard** (`perf/3a-tex-vmwatch`): port `vm_watch.c` for texture ranges with `vm_note_write()` on all host writers and `VM_WATCH_VERIFY=1` (0 mismatches). Target: eliminate ~99% of redundant `TEXCS` hashes and free the 3 `TEXCS` threads. (Phase 3B parallel command lists only if `rf exec` remains > 14 ms on heavy streets after 3A.)
3. **Phase 4 Path B — SPU `w6` compute** (`perf/4-spu-regions`): port `spu_regions` for the 3 hot `w6` job modules with `SPU_REGIONS_CHECK=1` + ovl 203/209 indirect entries. Follow up on `w2`'s `1.96 ms` idle-poll only if main-path time still caps FPS after `w6` codegen.
