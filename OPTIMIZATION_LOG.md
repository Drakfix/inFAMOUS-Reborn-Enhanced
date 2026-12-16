# inFAMOUS Reborn Enhanced — Optimization & Experiment Log

This document records every optimization, bug fix, revert, and benchmark measurement tested on `inFamous Reborn Enhanced` (`main` branch, forked from upstream `06a6555`).

---

## 1. Test Hardware & Target

- **CPU:** AMD Ryzen 7 5800X3D (8C / 16T Zen 3)
- **GPU:** NVIDIA GeForce RTX 4060 (8 GB VRAM)
- **RAM:** 32 GB
- **OS:** Windows
- **Target:** Smooth native 1080p (`RES_SCALE=1.5`, `TEX_ANISO=16`, `UPSCALER=off`, `FSR_FG=0`) at 60 FPS with `LOD_CLASS_SCALE=1.5` (user-rejected `1.0x` pop-in), zero fast-movement flicker, and zero audio stutter/cutoffs.
- **Upstream Base Commit:** `06a6555` (`Merge pull request #41 from EddyGameDev/lowcpu-width-default`)

---

## 2. Commit History (`d83aba0` -> `f3871c5`, 18 commits)

| Commit | Date | Summary |
| :--- | :--- | :--- |
| `d83aba0` | 2026-12-05 | **Baseline fixes:** PR #100 D3D12 cubemap face alignment & `dbt_supported()` guard; QPC 1 ms audio wait foundation. |
| `bc40f80` | 2026-12-05 | **CPU/SPURS & Cache:** CPU/SPURS tuning, O(1) RSX texture cache, ThinLTO + PGO + VMX codegen, WASAPI QoL, DLSS/FSR SDK support. |
| `c5c38dd` | 2026-12-05 | **Hybrid Lean & Guards:** Zero-alloc DLSS tracker, 16-CPU SPURS hybrid lean experiment, `Alt+F4` guard, city LOD/VCB defaults (`ANIM_LOD=1`, `LOD_CLASS_SCALE=1.5`). |
| `3006101` | 2026-12-06 | **Non-Mult-4 BC Textures & Hotkeys:** CPU decode for non-multiple-of-4 BC textures (fixed ~200 failed creates/frame + black units), negative cache, `DEBUG_HOTKEYS` gate (`F3`/`F4`/`F6`/`F8`/`F9`). |
| `8fc1ba6` | 2026-12-06 | **FIFO/Textures/SPU:** Fast FIFO state packets (`GCM_STATE_PACKET=1/2`), parallel `TEXCS` + `TEX_FAST_DECODE`, `VC_SWD+DRW` experiment, lifted `ovl 202`/`211` SPU misses, wired `ADAPT_LOD`, AVX2/MOVBE scaffold. |
| `2761c6d` | 2026-12-06 | **Correctness & Pacing Fixes:** Fixed 30 FPS slow-mo `dt` clamp (`vm_base[0x008F8696u] = 1`), fixed `PRESENT_VSYNC=1` + `UI_FPS_CAP=60` double-pacing, disabled `ANIM_LOD=0` & `ADAPT_LOD=0`, switched to hardware `VC_WW=1`, elevated `SPURS inst1 w3`, FSR Native AA auto-enable. |
| `c1d93dd` | 2026-12-06 | **Hardware Replay & Scheduling:** Wired `DRW=1` replay memo onto hardware-exact `VC_WW=1` (`MEM_WRITE_WATCH`), AVX2 `vc_ib_fill()` FastKey index fill, restored full 16-thread CPU scheduling (`PS3_AUDIOCORE_MIN_CPUS=20`). |
| `b018dce` | 2026-12-06 | **Memory/Polling/LOD Tiers:** Doubled `VCACHE_MB=1536`, added `442B80:16` to `LWCOND_SITE_POLL`, added per-tier `LOD_CLASS_SCALES="0.67,0.75,0.82,0.92,1.0,1.0"`, tested `SPURS_INST1_NAP=1`. |
| `ea8803d` | 2026-12-06 | **Audio Hotfix:** Restored `SPURS_INST1_NAP=0` and `s_freq / 500` after `SPURS_INST1_NAP=1` caused audio choppiness. |
| `09d691d` | 2026-12-06 | **16-CPU SPURS + VP Runs + MEMLEAN:** Precomputed `vp_record_cb()` constant runs (`VPVSEntry::crun_*`) + stacked WC viewport epilogue flush, `VCB_CMP=0`, extended `ppu_memacc_v243.py` `--list=ALL` across all 27,305 lifted PPU functions (`PORT_PPU_MEMLEAN=ALL`), added `PORT_CPU_ARCH=znver3`. |
| `e6395ed` | 2026-12-06 | **`SRV_ALIAS` & `TEXCS` Bit-Scan:** Extended `SRV_ALIAS` across shadow-receiving draws (`zeta_off`/`shkey`), eliminated ~25k unused `CreateShaderResourceView(NULL)` calls/frame (`fp_tex_mask`), cached `srv_heap` base handle, `__builtin_ctz` bit-scans in `tcs_scan_publish`. |
| `6c9c95e` | 2026-12-06 | **Explosion Audio Un-Starve:** Restored `v241a_lean()` `lim = 17` (`0x20|0x02|0x01` masked) after `lim = 12` allowed 50+ spinning lane workers to starve `cellAudio`. *(Paired with fresh 113.4 MB Zen 3 `PORT_PGO` rebuild.)* |
| `5e1d337` | 2026-12-06 | **SPU/RSX Hot-Helper Inlining:** Inlined `spu_img_restore`, `g_spu_ovl_fast_skip`, `ctx->mfc_cached`, and 3 `spu_coh_is_reserved` sites; added 256-bit `s_off_rt_bloom` filter, cached `samp_table_for_draw()`, bit-scanned `dr_cube_mask()`. |
| `064f6c4` | 2026-12-06 | **TEX_WW / Surgical w6 Spin / Stretch:** Added `TEX_WW` (later reverted), surgical `w6`-only `60 us` `spurs_lane_spin_us_for()`, enabled `AUDIO_STRETCH=1` (`1.25`). |
| `4cb017b` | 2026-12-06 | **Revert `TEX_WW` + DLL Telemetry:** Removed regressed `TEX_WW` (`rsx_d3d12_backend.c`), added external DLL module resolution to `[TELEM-CPU]` (`ppu_loader.cpp`). |
| `a1fbf6d` | 2026-12-06 | **High-Res Audio Waitable Timer:** Replaced 98%-CPU QPC spin in `audio_precise_wait_win32.h` and `cellAudio.c` with `CREATE_WAITABLE_TIMER_HIGH_RESOLUTION`, restored `AUDIO_STALL_MAX=24`, set `PS3_AUDIOCORE_MIN_CPUS=16`. |
| `300a063` | 2026-12-06 | **Ahead-Slot Audio Resync Experiment:** Added `audio_find_ahead_ready()` + `AUDIO_STALL_MAX=2` *(immediately reverted in `f3871c5` after backwards-wrap `d=7` regression)*. |
| `f3871c5` | 2026-12-06 | **Clean Audio + `brbDriver` Poll Cap:** Reverted `cellAudio.c` to `a1fbf6d`, moved `PS3_USLEEP_CAP` ahead of `PS3_AUDIO_PRECISE_WAIT` in `sys_timer.c`, enabled `PS3_USLEEP_CAP=0055AFDC:250` and `AUDIO_STALL_MAX=8`. |

---

## 3. What Worked (Verified Gains & Fixes Active in `Play inFamous.cmd`)

- **Clean Audio Pipeline — Zero Stutter & Zero Cutoffs (`d83aba0`, `2761c6d`, `a1fbf6d`, `f3871c5`):**
  - Replaced `audio_precise_wait_1ms()` / `audio_sleep_short()` 98%-CPU `TIME_CRITICAL` QPC busy-spin with Windows `CREATE_WAITABLE_TIMER_HIGH_RESOLUTION` (`audio_precise_wait_us()`): cut `audio_mix_thread_func` from **`98%` to `< 2%` CPU**, dropping total process CPU from `1009–1027%` to **`845–886%`** and freeing a full Zen 3 core.
  - Enabled `PS3_AUDIOCORE_MIN_CPUS=16` (1 dedicated physical core for `w3` mixer), `PS3_USLEEP_CAP=0055AFDC:250` (cut `brbDriver` poll wait time in half: `1.13 ms -> 0.54 ms`), and `AUDIO_STRETCH=1` (`AUDIO_STRETCH_MAX=1.25`) + `AUDIO_STALL_MAX=8`.
  - **Verified in real play (`Play inFamous.cmd`):** audio is clean with no lag and no cutoffs.
- **Engine Timing & Visual Correctness (`3006101`, `2761c6d`, `c1d93dd`):**
  - Fixed 30 FPS slow-motion `dt` clamp (`vm_base[0x008F8696u] = 1`) and `PRESENT_VSYNC=1` + `UI_FPS_CAP=60` double-pacing.
  - CPU-decoded non-multiple-of-4 BC textures (fixed ~200 failed D3D12 texture creates/frame and black units).
  - Wired `DRW=1` batch replay (`90–91%` replay) onto hardware `MEM_WRITE_WATCH` (`VC_WW=1`), eliminating fast-movement texture flickering.
- **Renderer, SPU & PPU Compiler Passes (`09d691d`, `e6395ed`, `5e1d337` + Zen 3 PGO):**
  - `SRV_ALIAS` across shadow-receiving draws raised alias cache hits **`84.6% -> 89.0%`**, cutting `srv` binding time `7.0–8.5 ms -> 3.0–5.0 ms` and `render_frame` `18–20 ms -> 12–16 ms`.
  - Inlined `spu_img_restore`, `mfc_cached`, `spu_coh_is_reserved`, and `g_spu_ovl_fast_skip`, cutting `w6` busy run duration **`375 us -> 226–235 us` (`-38%`)**.
  - Rewrote all **27,305** lifted PPU functions with `MEMLEAN=ALL`, compiled with ThinLTO + `-march=znver3` + 113.4 MB gameplay `enhanced-znver3.profdata`.

---

## 4. What Did NOT Work / Was Reverted (Do Not Repeat)

- **`SPURS_INST1_NAP=1` (`b018dce`, reverted in `ea8803d`):** Caused subtle audible audio choppiness. Keep `SPURS_INST1_NAP=0`.
- **`VC_SWD=1` Software Dirty Watch (`8fc1ba6`, replaced by `VC_WW=1` in `2761c6d`):** Missed FIOS/PPU writes, causing severe fast-movement texture flickering.
- **`ANIM_LOD=1` & `ADAPT_LOD=1` (`c5c38dd`/`8fc1ba6`, disabled in `2761c6d`):** Halved animation rate to 30 Hz and pulled draw distance below PS3 `1.0x`.
- **Reserving Multiple Physical Cores on 16-Thread CPU (`2761c6d`, `Profile MainCore.cmd`):** Locking `main` + `w3` (leaving only 6 cores for FIFO, render, and SPU pools) slowed heavy traversal down (`28–30.5 ms/frame`). Keep only `PS3_AUDIOCORE_MIN_CPUS=16` (1 reserved core for `w3`) until SPU/RSX thread count drops.
- **`v241a_lean()` `lim = 12` on 16-Thread CPUs (`09d691d`, reverted in `6c9c95e`):** Let 50+ SPU lane workers busy-spin and starve audio during explosions.
- **`TEX_WW` Write-Watch Texture Checksum Skip (`064f6c4`, reverted in `4cb017b`):** Skipped only `29 / 1,041` textures/frame (`s_ww_done == s_ww_epoch` rarely matched) while tripling `VC_WW` polled memory (`70 MB -> 225 MB`).
- **`audio_find_ahead_ready()` + `AUDIO_STALL_MAX=2` (`300a063`, reverted in `f3871c5`):** When the 8-slot ring emptied, jumping ahead caught the next freshly written slot (`d=7` backwards wrap), looping `stalled 2 -> skipped 7` and producing severe crackling and slow-mo (`137.7 blocks/s`).
- **`Profile inFamous.cmd` Self-Inflicted Audio Mutes:** `PS3_PROF_MAIN=2` + `PS3_TELEM=1` uses `SuspendThread` across all 44 SPU threads every 10 s, causing 0.5–1 s audio mutes only while profiling.

---

## 5. Current Verified Bottleneck Profile — The 3-Way 27 ms Wall

Despite the audio fixes and incremental speedups, **normal open-city traversal still averages ~36–40 FPS (`25–28 ms/frame`) with dips to ~32 FPS** (`55–60 FPS` only in alleys/sky). Resolving `[PROF-FN]` symbols from `profile.err.log:7453–7457` (**16,000–18,240 draws/frame** at `LOD_CLASS_SCALE=1.5` = `2.25x` console area) proves **three separate CPU threads are all hitting 20–27 ms simultaneously**:

| Wall Thread | Frame Time (36 FPS Cap) | Exact Proven Breakdown (`profile.err.log` + `.map`) |
| :--- | :--- | :--- |
| **1. RSX FIFO Thread** | **`27.32 ms/frame`** | `d3d12_draw_indexed_one` (`39.4%`, ~10.7 ms) + `gcm_rsx_process_fifo_unlocked` & `rsx_process_method` (`19.2%`, ~5.2 ms) + `vp_record_cb` (`14.9%`, ~4.1 ms) + `XXH3`/`vc_lookup`/`vib_build` (`9.8%`, ~2.7 ms). |
| **2. D3D12 Render Thread (`rf exec`)** | **`20.55 ms/frame`** | `tex` bind/checksum checks (`7.00 ms/frame`, 63k binds & ~1,000 CPU texture hashes/frame + 3 `TEXCS` threads) + `~13.55 ms/frame` serial recording of 17,000 draws onto **one** D3D12 command list. |
| **3. PPU Main Thread + SPU `w6`** | **`27.63 ms/frame`** | `12.01 ms/frame` (**47%**) waiting (`func_0041FC38` `29.9%` + `sys_timer_usleep` `8.7%`) on **SPU `w6` world-cull** (`jobmod_50f371dc382d`, `jobmod_2e6aac472eee`, `jobmod_e8de8458194f`) + **`15.62 ms/frame`** in ~600 lifted PowerPC functions (`func_00287058` `5.8%`, plus prologue/epilogue guest-stack saves and call-boundary `ctx->gpr` spills). |
| **GPU (`RTX 4060`)** | **`0.03 ms` wait** | GPU busy time ~6.5–9 ms/frame (**~70% idle**). |

**Why single-thread tweaks stopped moving FPS:** Because Wall 1 (`27.3 ms`), Wall 2 (`20.6 ms`), and Wall 3 (`27.6 ms`) run concurrently every frame, speeding up only one thread leaves frame rate pinned to whichever `27 ms` thread finishes last.

---

## 6. Architectural Overhaul Plan

**Superseded by [PERF_PLAN.md](PERF_PLAN.md)** (measurement-first ordering). See [OVERHAUL_ROADMAP.md](OVERHAUL_ROADMAP.md) for the full technical comparison with `soyjxck/dod3-recomp`, `irnutsmurt/Cubic.Heroes`, and `otavix010/gow-ascension-pc`, plus the 4-stage architectural overhaul roadmap, scope, LOC, and time estimates.

---

## 7. Phase 0 — Benchmark setup

### Kept

- Sections 3.1–3.2 add a two-run route, an opt-in 15-second parity capture, and an isolated Python analyzer with fixture tests. The capture keeps legacy A/B masks fixed.
- One launcher invocation now captures both runs, saves them to a unique folder, and packages the logs and analyzer report. A Windows smoke test used a fixture in place of gameplay and confirmed that two sessions produce two separate ZIPs while preserving an existing log.

### Reverted

- None.

### Diagnostics

- Benchmark parity uses the independent phase counter. Completed phases contain frame samples for p50/p99, RFBOUND windows split at phase boundaries, and phase-tagged audio windows. The analyzer excludes audio windows that cross a phase transition.
- The enhanced Release build linked and all five isolated analyzer tests passed on synthetic fixtures.

### Baseline captures (2026-12-08)

Both safe-zone route captures used legacy mask `0x0` and ABX bits `0x83F` throughout. The sessions lasted 291 and 276 seconds from launch to exit. The analyzer used completed gameplay windows.

| Capture | World frames (0 / 1) | FPS (0 / 1) | FPS delta | p50 ms (0 / 1) | p99 ms (0 / 1) | Frames > 50 ms (0 / 1) |
|---|---:|---:|---:|---:|---:|---:|
| Run 1 | 6,875 / 5,886 | 50.99 / 48.43 | −5.02% | 18.88 / 20.00 | 32.20 / 32.59 | 4 / 5 |
| Run 2 | 5,858 / 5,796 | 48.89 / 48.37 | −1.08% | 20.01 / 20.28 | 32.68 / 32.53 | 6 / 2 |
| Pooled | 12,733 / 11,682 | 50.00 / 48.40 | −3.21% | 19.37 / 20.13 | 32.29 / 32.53 | 10 / 7 |

- Use **5.02%** as the working FPS noise floor for this route, the larger absolute within-run parity gap. This is an observed spread from two captures.
- **CHECK** reported zero mismatches. **Audio** reported zero underrun pads. Pooled phase 0 / 1 audio rates were 186.99 / 187.06 blocks/s, late holes were 126 / 93, and give-ups were 5 / 3. Run 1 had 1 / 3 give-ups. Run 2 had 4 / 0.
- The feature-test verdict was **FAIL** for both runs and the pooled comparison. This records baseline parity variance with identical feature settings.
- FIFO-walk accounted for 13,868 of 24,413 RFBOUND frames (56.8%). Mean fence wait was 1.59 / 1.51 ms. The earlier heavy-street profile measured 278 of 300 frames (92.7%) and 4.74 ms fence wait. Recheck the bottleneck on the benchmark route before using that earlier profile to select an optimization.

### Dense-route protocol follow-up

The earlier 5.02% noise estimate came from 15-second windows on the original route and applies to that protocol. The dense-route follow-up uses six-second adjacent pairs, VSync and the FPS cap off, and error-rate tolerances for audio.

### Uncapped dense-route baseline (2026-12-09)

Both captures lasted 267 seconds, reported VSync and both frame caps off at startup, and held the legacy mask at `0x0` and ABX bits at `0x83F`. Each contributed 20 adjacent six-second pairs. Two otherwise eligible unpaired windows were excluded.

| Capture | Paired FPS delta | 95% CI (FPS) | Pair-difference SD (FPS) | FIFO-walk | Render exec |
|---|---:|---:|---:|---:|---:|
| Run 1 | +0.261 (+0.65%) | −2.129 to +2.650 | 5.105 | 58.9% | 16.53 ms |
| Run 2 | −0.269 (−0.68%) | −1.855 to +1.318 | 3.390 | 55.0% | 16.58 ms |
| Pooled | −0.004 (−0.01%) | −1.388 to +1.380 | 4.286 | 57.0% | 16.55 ms |

- **Working noise margin for a comparable 40-pair test:** about ±1.39 FPS (±3.5% at roughly 39.7 FPS), from the pooled interval. The larger observed absolute run-level delta was 0.68%. The pair-to-pair standard deviation was 4.29 FPS.
- Pooled phase 0 / 1 had 9,478 / 9,449 world frames, 39.69 / 39.64 FPS, p50 of 24.49 / 24.53 ms, p99 of 43.05 / 42.91 ms, and 24 / 31 frames over 50 ms.
- **CHECK** logged zero mismatches. **Audio** was within tolerance under the paired error-rate gate. There were zero underrun pads. Late holes rose from 85 to 115, with a mean paired increase of 8.90/min and a 95% interval of −27.83 to +45.63/min. Give-ups were 2 / 5.
- Both runs and the pooled result failed the feature gain gate because the FPS intervals crossed zero. They are valid same-settings baselines.
- The route met the FPS range and FIFO-walk majority targets. Mean render-thread execution was 16.55 ms, below the 18 ms target. Mean fence wait was 2.03 / 2.02 ms. The player reports that this is likely the heaviest available route in the current area. Use these captures as the current-area reference. Keep 18 ms as a comparison point if a heavier area becomes available.

### Pooled gates and FPS-cap check

- The pooled comparison decides the result. Per-run verdicts are informational. Route consistency warns outside 36–44 pooled FPS or below 50% FIFO-walk. Reanalyzing the current reference gave 39.66 FPS and 57.0% FIFO-walk.
- Three or more rate-adjusted extra underrun pads fail the point-estimate gate. Late holes and give-ups retain the paired confidence-interval rule. The eight-extra-pad fixture failed as expected and all 11 analyzer tests passed.
- The one-run 40 FPS cap check passed with both fixture logs and a live 47-second capture on 2026-12-09. `[BENCH]` reported VSync off and the 40 FPS cap active at startup. `[FPSCAP]` confirmed live pacing, including a 40.00 FPS interval with 400 of 400 frames waiting. Reanalysis returned **INVALID** and reported both cap markers. The uncapped reference remains the baseline.
- **Pipeline balance on the reference:** `[RFBOUND3]` "inside the FIFO walk" averaged 23.90 / 23.88 ms across the 41 one-put windows in each capture. The main path is about 23 ms (25.2 ms frame minus 2.0 ms fence). The two stages are nearly balanced, so FIFO work alone is capped near +8% and main-path work alone near +5%. See PERF_PLAN.md section 2.

---

## 8. Phase 1 — Diagnostics (`perf/1-diag`, 2026-12-15)

### Kept

- Opt-in diagnostic instrumentation (`TWDECOMP`, `FIFOPROF`, `TEXCHURN`, `DIAG_PHASE`), analyzer support, and `--diag` / `--lod` launcher modes (`e5716ed`, `cf09e58`). No default behavior changed.
- Installer lock/patch alignment (`64083aa`) so fresh builds match the SPU entry points added in `8fc1ba6`.

### Reverted

- None.

### Diagnostics

- **Capture route note:** All four Phase 1 captures (`--diag`, `--lod 1.0`, `--lod 1.25`, `--lod 1.5`) used the **scripted route** (`tools/auto_route.py`, ~3 min street sweep + 25 s explosions, VSync/FPS cap off, 19 adjacent 6 s pairs per run) on the fresh installer build (`build-install` / `build-enhanced`). **The manual dense-street route was not used in Phase 1.** All runs passed audio health within tolerance (0 underrun pads) and 0 CHECK mismatches.
- **Scripted-route reference (`LOD_CLASS_SCALE=1.5`, instruments OFF):** `--diag` Phase 0 measured **54.12 FPS**, **58.7% FIFO-walk**, frame **18.44 ms**, fence **1.95 ms**, main path **~16.5 ms**, FIFO walk **17.03 ms** (Run 1 clean 1.00 put/frame), render exec **9.06 ms**, task-wait **7.44 ms**, and **9,653 draws/frame** (`--lod 1.5` matched at **53.56 FPS**, **52.5% FIFO-walk**, **17.34 ms** FIFO walk, **9,381 draws/frame**, single-run A/A 95% CI ±1.9 FPS). Compare scripted runs only against this scripted-route reference, not against the manual dense-street reference (`39.66 FPS`, `57.0%` FIFO-walk, `23.9 ms` FIFO walk, `10.1 ms` task-wait).
- **Accounting, coverage & instrumentation overhead:** `[TWDECOMP]` (`7.38 vs 7.38 ms`) and `[FIFOPROF]` (`19.35 vs 19.35 ms/put`) match their independent totals by construction because unattributed/unscoped time lands in `other`; real attributed coverage is **88.9%** of task-wait classified (`11.1%` in `other`) and **93.9%** of FIFO walk in named scopes (`6.1%` in `other`). Combined `--diag` FPS cost was **-4.207 FPS (-7.77%, 95% CI [-5.900, -2.513] FPS)** (>3% threshold), driven by `FIFOPROF` per-scope QPC overhead (+2.24 ms/frame on Run 1, +1.56 ms fence wait); `TWDECOMP` (-0.06 ms) and `TEXCHURN` (-0.11 ms) overhead was negligible.
- **D1 (`docs/perf/diag-1.md`):** Across classified waits (`6.56 ms`, 88.9% of `7.38 ms` `tw(all)`), **SPU execution is 4.52 ms (68.9%)**, pickup latency is **0.07 ms (1.1%)**, and idle-poll is **1.96 ms (29.9%)**. `w6` is **97.3% exec** (`2.15 / 2.21 ms`), `w9` is **100% exec** (`0.72 ms`), and `w2` is **45.6% exec / 54.1% idle-poll** (`1.65 / 1.96 ms`). Because the extra ~2.7 ms of task-wait on the manual dense-street reference (`10.1 ms`) was not decomposed, **Phase 4 Path B (`spu_regions` for the 3 hot `w6` job modules)** is **provisional** (with `w2` idle-poll kept as a real scheduling candidate) pending one manual dense-street `--diag` run before Phase 4.
- **D2 (`docs/perf/diag-2.md`):** Out of **781.84 hashed textures/frame**, **777.38 (99.43%) are unchanged**, only **2.15 (0.27%) changed**, and **2.30 (0.29%)** are fresh uploads. Old `TEX_WW` conditions passed only **17.37/frame (2.22%)** (`stale_epoch = 4.66/frame`) due to bookkeeping causes (shared 1 MB `VC_WW` chunks and async epoch lag). **Decision:** Phase 3A **fix write-watch** (texture-only ranges, dedicated epoch, `TEX_WW_CHECK=1`), with VEH (`vm_watch.c`) as fallback if `TEX_WW_CHECK=1` shows shared-page misses.
- **D3 (`docs/perf/diag-3.md`):** FIFO self-time (`19.35 ms/put` raw, `other` = 6.1%, scaled to `17.2 ms` uninstrumented): **66.1% candidate parallelizable** (`vertex` 35.7% + `constants` 14.8% + `record` 15.6%; `50.5%` conservative without `record`) and **33.9% sequential** (`method` 22.1% + `other` 6.1% + `pipeline` 3.6% + `texture` 2.1%). `vertex` touches shared state (`vc_lookup` cache + upload buffer; see `PERF_PLAN.md` §5.2), and per-scope QPC cost may overstate small-scope categories. **Decision:** Proceed with **Phase 2 (parallel draw prep)**; even the 50.5% conservative share justifies it.
- **D4 (`docs/perf/diag-4.md`):** Separate single-run scripted sessions: `LOD 1.0` = 8,459 draws / 14.39 ms FIFO / 6.67 ms rf exec / 59.55 FPS (16.1% FIFO-walk); `LOD 1.25` = 8,694 draws / 14.95 ms FIFO / 7.17 ms rf exec / 58.62 FPS (24.9% FIFO-walk); `LOD 1.5` = 9,381 draws / 17.34 ms FIFO / 8.94 ms rf exec / 53.56 FPS (52.5% FIFO-walk). `1.0` vs. `1.25` (`0.93 FPS`) is within session-to-session noise; `1.25 -> 1.5` (`-5.06 FPS`) is clearly real. Slopes: **~3.20 ms / 1k draws FIFO walk**, **~2.46 ms / 1k draws rf exec**, **~0.05 ms / 1k draws task-wait**.
- Full decision table recorded in `docs/perf/phase1-decisions.md` (awaiting user approval before Phase 2).
- **Observation (legacy `fp_uh` hash families):** In `rsx_d3d12_backend.c` (`vp_record_fpcb_core`), an FP-memo miss sets `dr->fp_uh` from `fpsnap_get` (FNV-1a hash from `fp_scan`), whereas a memo hit sets `dr->fp_uh` from `fp_memo_match` (a different 64-bit hash `mh`). Because `fp_uh` is used as a cache key (`lod_sky_apply` / PSO lookup), a memo miss can cause an extra cache miss downstream. Recorded for later; not changed in Phase 2.

---

## 9. Phase 2 — Parallel Draw Prep (`perf/2-drawprep-mt`, 2026-12-15)

### Step 2b — Single-thread walk split (`DRAWPREP_THREADS=0`)

- **Design:** `docs/perf/phase2-design.md` (`89e99c9`, addendum `f3b011f`). Implemented snapshot → prep → record on the FIFO thread in `ps3recomp/libs/video/rsx_drawprep_mt.{h,c}` with minimal hooks in `rsx_d3d12_backend.c`, plus `[DRAWPREP_MT]` parsing and unit tests in `tools/bench_analyze.py` (14/14 tests pass). All gates (`DRAWPREP_MT`, `DRAWPREP_MT_PHASE`, `DRAWPREP_THREADS`, `DRAWPREP_MT_CHECK`) default OFF in C.
- **CHECK (`20261215-203204-5dfux4q1.zip`, scripted `--lod 1.5`, 304 s, `DRAWPREP_MT_CHECK=1`):** **0 mismatches** across all 10 oracle checks (`r1`–`r10`: slot/count invariants, `vp_cb` `b0` bytes, guest index drift, `D3D12DrawRecord` legacy oracle + `fp_uc` bytes, guest FP-ucode drift, expanded vertex stream readback through IB+VB/`s_dp_vc_shadow`, and `vp_fpcb` `b1` bytes).
- **Scripted A/B (`20261215-203910-oqumvub9.zip`, 2 runs, 38 pairs, `DRAWPREP_MT=1 DRAWPREP_THREADS=0 DRAWPREP_MT_PHASE=1 DRAWPREP_MT_CHECK=0`):**
  - **Mean FPS:** `53.75` OFF vs `52.70` ON (**-1.118 FPS / -2.08% paired, 95% CI [-2.594, +0.357] FPS**, within noise).
  - **Frame p50 / p99:** `17.88 / 30.95 ms` OFF vs `18.20 / 31.05 ms` ON (`p99 +0.10 ms`); **Frames > 50 ms:** `11` vs `11`.
  - **FIFO walk (`RFBOUND3`):** Run 1 (1.00 puts/frame) `16.58 -> 17.28 ms` (**+0.70 ms** net split overhead); pooled `17.43 -> 18.03 ms` (+0.60 ms).
  - **Audio / CHECK:** Audio within tolerance (`0` underrun pads); `0` CHECK mismatches.
- **Step 2c Go/No-Go Telemetry (`[DRAWPREP_MT]`, pooled Phase 1):**
  - **Queued share of active draws:** **98.87%** (`9,625.55` queued draws/frame; `71.74` `fb_merge`, `38.21` `fb_arrays`, `0.00` other fallbacks).
  - **Drains/frame:** **65.40**; **median draws/drain:** **38.07** (threshold ≥ 16 -> **GO**); **draws in batches ≥ 8:** **99.48%** (threshold ≥ 60% -> **GO**).
  - **Histogram:** `1`: 15.80%, `2–7`: 17.98%, `8–15`: 7.39%, `16–63`: 16.67%, `64+`: **42.15%**.
  - **Snapshot cost:** **16,559 KB/frame**, **0.00** full 8 KB constant copies/frame, **2.41 ms/frame** snapshot emit time (interning `cur_texs[16]` per §7.5 is a strong candidate in Step 2c to trim sequential snapshot copy cost).

### Step 2c — Parallel draw prep worker pool (`DRAWPREP_THREADS=3`, +0 net new threads)

- **Implementation:** Reused the existing `VTX_ASYNC` worker pool (`va_thread`, 3 workers, **23 -> 23 total threads / +0 net new threads**) in `ps3recomp/libs/video/rsx_drawprep_mt.{h,c}` and `ps3recomp/libs/video/rsx_d3d12_backend.c`. Streaming 16-snapshot chunk dispatch overlaps worker prep with FIFO walk; workers run lock-free read-mostly vertex (`DRW`/`VCACHE`/`VC_FASTKEY` hits + per-worker CPU staging on misses), vertex CB (`b0`), and fragment CB (`b1` via `FPR_FAST` or read-only `fp_memo_match` + `s_fpsc` lookup with per-worker `FPCB_STAGE` dedup). Ordered 4-way drain merge on the FIFO thread deduplicates vertex cache misses by key (`dup_miss`), runs FP misses in order, and binds sampler tables (`dp_samp_table_for_draw`) post-drain so workers never touch D3D12 objects. Added drain-cause counters, draw-weighted histogram (`ae8d562`), and contention telemetry (`drain_wait_ms`, `merge_ms`, `worker_busy_ms`, `worker_spin_ms`, `dup_miss`) to `[DRAWPREP_MT]` and `tools/bench_analyze.py` (14/14 unit tests pass). All gates still default OFF in C.
- **CHECK (`20261215-214007-r45_j08x.zip`, scripted `--lod 1.5`, 306 s, `DRAWPREP_MT=1 DRAWPREP_THREADS=3 DRAWPREP_MT_CHECK=1`):** **0 mismatches** across all 39 active phases (~5M draws) and all 10 oracle checks (`r1`–`r10`); confirmed 3 `vertex worker` threads (+0 net new threads).
- **Scripted A/B (`20261215-214543-8z9fjo04.zip`, 2 runs, 38 pairs, `DRAWPREP_MT=1 DRAWPREP_THREADS=3 DRAWPREP_MT_PHASE=1 DRAWPREP_MT_CHECK=0`):**
  - **Verdict:** **PASS**
  - **Mean FPS:** `56.97` OFF vs `57.84` ON (**+0.831 FPS / +1.46% paired, 95% CI [+0.072, +1.591] FPS**, SD `2.292` FPS).
  - **Frame p50 / p99:** `17.29 / 25.39 ms` OFF vs `17.01 / 25.22 ms` ON (`p50 -0.28 ms`, `p99 -0.17 ms`); **Frames > 50 ms:** `7` vs `7` (`+0`).
  - **FIFO walk (`RFBOUND3`):** Run 1 (clean 1.00 put/frame) **`15.58 -> 11.05 ms` (-4.53 ms, -29.1%)** at `8,794 -> 9,083` draws/frame; Run 2 Phase 1 **`11.17 ms`** (Phase 0 had startup non-world puts).
  - **Bottleneck shift:** **FIFO-walk-bound frames dropped `4,276 -> 85` (-98.0%, from 33.1% to 0.65%)**; **RFBOUND Fence wait dropped `0.74 -> 0.03 ms` (-0.71 ms)**; **Main-bound frames rose `8,619 -> 13,058` (99.3%)**. Scripted-route FPS is now capped by the ~17.3 ms main path; denser manual-route scenes (FIFO-walk >50% at 22–26 ms) should see the full ~4.5 ms FIFO-walk reduction in Step 2d.
  - **SPURS / Thread health:** `tw(all)` `7.34 -> 7.53 ms` (**+0.19 ms**, within `+0.30 ms` cap); **23 -> 23 threads (+0 net new)**.
  - **Audio / CHECK:** Audio **within tolerance** (`0 -> 0` underrun pads, late holes `52 -> 11` / `-13.04/min`, give-ups `5 -> 0` / `-1.56/min`, blocks/s `187.31 -> 187.51`); **0 CHECK mismatches**.
- **Step 2c Contention & Drain Telemetry (`[DRAWPREP_MT]`, pooled Phase 1):**
  - **Queued share:** **99.02%** (`8,993` draws/frame); **drains/frame:** **51.44** (`dr_merge=41.47`, `dr_clear=6.06`, `dr_arrays=3.90`, `dr_sync=0.00`, `dr_split=0.00`, `dr_cap=0.00`, `dr_other=0.00`).
  - **Batch sizing:** median **64.67** draws/drain; **draw-weighted 64+ = 95.92%** (`dw1=0.07%`, `dw2_7=0.31%`, `dw8_15=0.34%`, `dw16_63=3.36%`).
  - **Costs:** `snap_ms = 2.39 ms/frame` (`15,401 KB/frame`, `full_cb = 0.00`), `drain_wait_ms = 0.25 ms/frame`, `merge_ms = 1.34 ms/frame` (total wait+merge `1.59 ms/frame`, mostly post-drain `dp_samp_table_for_draw` across ~9k draws + FP misses), `worker_busy_ms = 6.54 ms/frame` (~2.18 ms/worker), `worker_spin_ms = 2.59 ms/frame`, `dup_miss = 3.27/frame`.



