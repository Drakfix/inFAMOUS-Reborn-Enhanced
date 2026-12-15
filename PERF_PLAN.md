# inFAMOUS Reborn Enhanced — Performance Plan (Handoff Spec)

**Audience:** the coding agent working on this repo.
**Supersedes:** the stage ordering in `OVERHAUL_ROADMAP.md`. Keep that file as background reading; follow this one.
**Goal:** heavy open-city traversal from ~36–40 FPS to a *measured* 50–60 FPS on Ryzen 7 5800X3D + RTX 4060, without visual, audio or gameplay regressions.

Read all of section 1 before writing any code. Most of this plan is about *proving* each step; the engineering is the smaller part.

---

## 1. Rules (non-negotiable)

1. **One change per branch, one purpose per commit.** Branch names: `perf/<phase>-<short-name>`. Never commit straight to `main`. The user merges.
2. **Every new behaviour is opt-in and A/B-able.**
   - Each feature gets an env var `<NAME>=1` (default **off** in the C code) and `<NAME>_PHASE=0|1`, which enables it only when `(g_ab_phase & 1) == phase`. Follow the existing pattern (`DRW_PHASE`, `TASKWAIT_ADAPT_PHASE`, `V241A_LEAN_PHASE`).
   - Do **not** change an existing default in C code. Defaults change only in `installer/infamous.toml` and `Play inFamous.cmd`, and only after a passing A/B (section 3).
3. **Every perf commit message includes numbers:** the `[ABFPS]` summary from the analyzer (section 3.2) for feature ON vs OFF from the same run, plus frame-time p50/p99 and the count of frames over 50 ms. No numbers, no commit. "Feels smoother" is not a result.
4. **Every change that touches rendering, SPU or PPU semantics ships with a CHECK mode** (`<NAME>_CHECK=1`). It runs the old and new paths side by side and reports mismatches to stderr (`[<NAME>-CHECK] mismatch ...`). The CHECK run must show **0 mismatches** before the perf A/B counts.
5. **A revert is a revert.** If you undo your own earlier change, the log entry says "reverted X (regressed Y)". Fixing a bug you introduced is not a gain and must not be listed under "What worked".
6. **Don't do the user's part.** You cannot play the game by hand. When a step needs a manual-route run, stop and give the user exactly what to run, what to do in game, and which log to send back (section 3.1). Don't guess results.
   - With the user's go-ahead for that test, you may run the **scripted route** yourself (`python -I tools/auto_route.py`, section 3.1). It is for quick A/B checks and diagnostics. Report its numbers against the scripted-route reference, never against the manual one. A phase's final result and any decision that depends on the dense-street workload still need the manual route.
7. **Estimates in days, not minutes.** If a task will take more than about 2 days, split it into smaller steps that each produce something that can be checked.
8. **Stop and report** (don't push on) if:
   - a CHECK mode shows mismatches you can't explain within one investigation pass;
   - an A/B fails the paired FPS, p99, audio, or CHECK gates in section 3.2 for a change that was supposed to help;
   - a phase's diagnostic result contradicts this plan's assumptions (section 2). This plan expects that to happen; report it and propose an adjustment instead of forcing the next step.
9. **Keep upstream mergeable.** Put new code in new files where practical (e.g. `ps3recomp/libs/video/rsx_drawprep_mt.c`) instead of growing `rsx_d3d12_backend.c` (already 16.7k lines).
10. **Don't touch:** audio pacing settings that are currently verified clean (`AUDIO_*`, `SPURS_INST1_NAP=0`, `PS3_USLEEP_CAP`, `v241a_lean` `lim=17`), unless the task is about audio. Every run's analyzer output must include the audio health line (section 3.2). An audio regression fails the change.

---

## 2. What we know (verified against logs; re-verify, don't assume)

The current-area reference is the uncapped safe-zone route in `BENCH_ROUTE.md` at `LOD_CLASS_SCALE=1.5`. The two captures contributed 40 adjacent six-second pairs at roughly 39.7 FPS. See `OPTIMIZATION_LOG.md` for the full results.

| Metric | Reference route | Basis |
|---|---:|---|
| Frame time | **25.2 ms** | RFBOUND world-frame average |
| Main-thread RSX fence wait | **2.0 ms** | RFBOUND fence |
| Main path, including SPU waits | **≈23 ms** | Estimate from 25.2 ms frame time minus 2.0 ms fence wait |
| Main-thread task-wait | **10.1 ms** | RFBOUND tw(all), part of the main path |
| FIFO walk per frame | **23.9 ms** | `[RFBOUND3]` "inside the FIFO walk", mean of the 41 one-put windows in each capture (23.90 / 23.88 ms) |
| Render-thread execution | **16.5 ms** | RFBOUND rf exec |
| FIFO-walk class | **57%** | Share of RFBOUND world frames |

**Scripted-route reference** (`tools/auto_route.py`, Phase 1 captures on the installer build, `LOD_CLASS_SCALE=1.5`, instruments off): **53.6–54.1 FPS**, frame **18.4–18.7 ms**, fence **1.5–2.0 ms**, main path **≈16.5–17.1 ms**, FIFO walk **17.0–17.3 ms**, rf exec **8.9–9.1 ms**, tw(all) **7.4–7.5 ms**, **52.5–58.7% FIFO-walk**, **≈9.4–9.7k draws/frame**. One run's A/A noise (19 pairs) was ±1.9 FPS (95% CI half-width). The route stands in one spot and pans the camera, so it is lighter than the dense street (13–16k draws) and its task-wait mix may differ. The analyzer's 36–44 FPS route warning is expected on it.

**The main path (≈23 ms) and the FIFO walk (23.9 ms) are nearly balanced.** The two threads run concurrently, so the slower one sets the frame time, and right now they are within about 1 ms of each other. Shrinking only one moves the limit to the other almost immediately:

- **FIFO work alone (Phase 2):** ceiling of about +8%. Removing the whole 2.0 ms fence wait brings the frame from 25.2 to about 23.2 ms (39.7 → 43 FPS), then the main path is the limit.
- **Main-path work alone (Phase 4, from D1):** ceiling of about +5%. Once the main path is faster than the FIFO walk, the frame cannot drop much below 23.9 ms (39.7 → ~42 FPS).
- **Larger gains need both stages to shrink.** Reaching 50 FPS (20 ms) needs the main path *and* the FIFO walk each under about 20 ms.

Start diagnostics with D1, because the roughly 10 ms of task-wait is the largest single item on the main path. But treat the main path and the FIFO walk as one paired target, not as alternatives. Report both after every phase.

The earlier heavy-street profile in `infamous-recomp/profile.err.log` remains useful context. It measured 28.66 ms frames, 4.74 ms fence wait, 21.5 ms render execution, 12.5 ms task-wait, and FIFO-walk in 278 of 300 frames. Use the current-area reference for route comparisons.

**Known failed attempts (don't repeat blindly):**
- `TEX_WW` skipped only 29 of 1,041 textures/frame. That points to an epoch/bookkeeping bug, not proof that write-watch can't work.
- `VC_SWD` missed FIOS/PPU writes (flicker).
- `lim=12` lean starved audio.
- `SPURS_INST1_NAP=1` caused choppy audio.
- Reserving extra physical cores slowed traversal.
- The `ahead-resync` audio change caused crackle.

---

## 3. Phase 0 — Benchmark and parity setup (do this first; ~2–4 days)

Nothing after this phase counts without it.

### 3.1 Benchmark run script (`Bench inFamous.cmd`)
- Copy `Play inFamous.cmd`. Set `PS3_AB=1`, `PS3_AB_SEC=6`, `RFBOUND=1`, `PS3_TELEM=1`, `PERF=1`. Collect both stderr logs in the launcher ZIP.
- Use VSync off and FPS cap off. A startup or live pacing warning invalidates the capture. Use the launcher's `--check-fps-cap` option for the one-run negative control.
- **Don't** enable `PS3_PROF_MAIN`. It suspends threads and causes audio mutes and frame spikes.
- Write `BENCH_ROUTE.md` for the user:
  - one fixed safe-zone checkpoint and a route through the dense open streets where traversal drops to 32–40 FPS (about 3 minutes plus 20–30 seconds of explosions);
  - the in-game settings to confirm (from `infamous-recomp/settings.ini`).
  - The user runs the route **twice** per test.
- **Scripted route:** `python -I tools/auto_route.py [launcher args]` launches `Bench inFamous.cmd`, drives a fixed route with `SendInput` and closes the game itself (two runs, or one for `--lod` / `--check-fps-cap`). Nobody can use the PC while it runs. See `BENCH_ROUTE.md`, "Scripted route".
- A/B is in-run: the same session alternates phases every 6 s and the analyzer pairs adjacent windows to reduce route variance. This is why every feature needs `_PHASE`.

### 3.2 Log analyzer (`tools/bench_analyze.py`, run with `python -I`)
Input: one or more `bench.err.log`. Output: a markdown table ready to paste into a commit message.
- Per phase parity (0/1): world frames, mean FPS, p50/p99 frame ms, frames over 50 ms (from `[ABFPS]`, `rsx_d3d12_backend.c` ~9289).
- Means of `[RFBOUND]` fields per phase: frame, fence, walk, rf exec, tw(all), and the class counts (main-bound / fifo-walk / rf-saturated).
- Audio health per phase: `[audio-rate]` blocks/s (target 187.5) and underrun pads, late holes, and give-ups per minute.
- Mismatch counts of every `[*-CHECK]` tag.
- Delta column (phase 1 − phase 0) and mean paired FPS difference with a two-sided 95% confidence interval. **PASS** is decided only on the pooled comparison and requires a positive lower bound, a pooled p99 increase of at most 0.5 ms, audio within tolerance, and zero CHECK mismatches. Per-run verdicts are informational. Three rate-adjusted extra underrun pads fail the point-estimate gate. Late holes and give-ups use the paired audio confidence intervals. See `BENCH_ROUTE.md` for window eligibility and audio thresholds. Active VSync or FPS limiting makes a run **INVALID**. Warn when the pooled workload falls outside 36–44 FPS or below 50% FIFO-walk.
- Note: the referenced `tools/abx_analyze.py` doesn't exist in this repo. Write a new analyzer.
- Add a unit test with a small fixture log.

### 3.3 Baseline
Have the user run the bench twice with no features on (`PS3_AB=1` still on, so phases are identical). The phase-0 vs phase-1 spread is your **noise floor**. Record it in `OPTIMIZATION_LOG.md`. Any later "gain" smaller than the noise floor is not a gain.

**Phase 0 is done when:** the user has two baseline logs, the analyzer runs on them, the noise floor is recorded, and the user has confirmed the FPS-cap negative control is marked INVALID.

---

## 4. Phase 1 — Diagnostics only (no optimizations; ~3–5 days)

Run **D1 first** on the current-area reference. Use its result to assess the main-path opportunity before recommending FIFO or render work. Each item produces a short write-up in `docs/perf/diag-<n>.md` with numbers. The **decision table at the end of this phase** picks what Phases 2–4 actually do.

### D1. What is the 10.1 ms task-wait made of?
- Per frame, for the waits the main thread does (`ps3_taskwait_begin/end`, `cellSpurs.c` ~3842), split the time for `w6` (and `w2`, `w9`) into:
  - **(a)** time at least one lane of that workload was actually executing SPU code;
  - **(b)** time with queued work but no lane running it (wake/pickup latency);
  - **(c)** time the workload was idle and the PPU was just polling.
- Existing pieces to reuse: `LANEPROF`, `[TWSPLIT]`, `[STALL]` late-pickup, `FRAMEREC=1` (F8 dump of 50 ms slices with per-wid busy time).
- Add one new compact line, `[TWDECOMP] w6 exec X ms / latency Y ms / idle-poll Z ms per frame`, gated by `PS3_TELEM=1`.
- **Decision:** if (b)+(c) > 50% of the wait, it's a **scheduling** problem and Phase 4 is SPURS scheduling work. If (a) dominates, it's **compute** and Phase 4 is SPU codegen.

### D2. Why did `TEX_WW` miss almost every texture?
- Re-read the `TEX_WW` implementation in commit `064f6c4` (reverted in `4cb017b`; check out the diff, don't re-apply it). Find why `s_ww_done == s_ww_epoch` rarely matched.
- Answer: was it an epoch/ordering bug, the poll running asynchronously one frame behind, the FIFO/GCM pages sharing ranges with textures, or textures genuinely rewritten every frame?
- Also measure how many of the ~1,000 hashed textures/frame are *actually* changed (hash differs) vs unchanged.
- **Decision:** if most are unchanged and the cause is fixable, Phase 3A is "fix write-watch". If textures share pages with constantly written data, Phase 3A is VEH page-guard (`soyjxck/ps3recomp` `runtime/memory/vm_watch.c`).

### D3. Where does FIFO walk time go on the reference route?
- The roadmap quotes `d3d12_draw_indexed_one` at 39.4% and `vp_record_cb` at 14.9%. Confirm whether those are inclusive (overlapping) or self time.
- Produce a self-time breakdown of the FIFO thread for one reference-route capture, split into:
  - method decode;
  - vertex/index resolve and hash (`vc_lookup`, `vib_build`, XXH3);
  - constant staging (`vp_record_cb`);
  - texture bind;
  - PSO/SRV prep;
  - draw-record write.
- List which parts depend on per-draw *sequential* state (they must stay on one thread) and which are pure functions of (state snapshot + guest memory) (they can move to workers).

### D4. Draw-distance cost curve
- The user runs the same reference route at `LOD_CLASS_SCALE` 1.0, 1.25 and 1.5 (one run each; `LOD_CLASS_SCALE_PHASE` isn't needed).
- Report draws/frame, FIFO walk ms, rf exec ms, tw ms and FPS for each.
- This shows how many ms each 1,000 draws costs, and gives the user a fallback (e.g. 1.25× may already reach 50 FPS).

### Decision table (fill in at the end of Phase 1 and get the user's approval before Phase 2)
| Diagnostic question | Evidence to record | Decision |
|---|---|---|
| **D1 first:** What accounts for the 10.1 ms task-wait? | Execution, queued latency, and idle-poll time on the reference route | If queued latency plus idle polling accounts for more than half the measured wait, choose SPURS scheduling for the main-path work. If execution dominates, choose SPU code generation. If neither dominates, collect more evidence before choosing. Estimate how many ms the chosen path removes from the main path. Any reduction below the 23.9 ms FIFO walk is only realized once FIFO work also shrinks, so state the expected FPS for main-path work alone (≈ +5% ceiling) and combined with Phase 2. |
| D2: Why did texture write-watch miss? | Real texture change rate and the cause of missed skips | Choose the Phase 3A approach based on whether the problem is bookkeeping, shared-page writes, or genuine texture churn. |
| D3: How much FIFO self time can move to workers? | Parallelizable self time, the resulting FIFO walk ms/frame, and its effect on the observed 2.0 ms fence wait | Compare the estimated gain with the baseline noise and the roughly +8% Phase 2 ceiling before recommending Phase 2. Phase 2 is still needed even when D1 wins, because the 23.9 ms FIFO walk caps main-path gains. |
| D4: How does draw distance shift the bottleneck? | Milliseconds per 1,000 draws on FIFO and render, task-wait, and FPS at each scale | Identify which optimization or draw-distance setting helps at each workload. |


---

## 5. Phase 2 — FIFO thread: parallel draw prep (~1–2 weeks)

**Target:** FIFO walk < 12 ms/frame in the heavy-street bench.

1. **Split the FIFO walk into two stages:**
   - **Sequential decode:** method decode and state tracking. It emits a compact per-draw *state snapshot* (everything a draw needs, copied by value, plus guest addresses) into a per-frame ring.
   - **Parallel prep:** a pool of N workers (start N = 3; `DRAWPREP_THREADS`) takes contiguous chunks of snapshots. Each worker does the parallelizable parts from D3 (vertex/index resolve, hashing, constant staging) and writes results into the draw-record slot at that draw's index. **Draw order is never changed.**
2. Shared caches (vertex cache, VP cache) need either read-mostly lookups with per-worker insert queues merged at the frame boundary, or striped locks. Measure contention; if it's > 1 ms/frame, redesign before tuning.
3. The FIFO thread publishes the frame to the render thread only after every worker has finished.
4. **`DRAWPREP_MT_CHECK=1`:** run the old serial path *and* the parallel path for every draw and `memcmp` the resulting `D3D12DrawRecord` (excluding fields that are legitimately pointer/heap-slot dependent; list them in a comment). Report mismatches.
5. Gates: `DRAWPREP_MT=1`, `DRAWPREP_MT_PHASE`.
6. **Reference-route ceiling:** about +8% from FIFO work alone (roughly 39.7 → 43 FPS). Use D3 to estimate a realistic gain and `[RFBOUND]` to identify the remaining limit. Also report the new FIFO walk ms/frame from `[RFBOUND3]`, since it sets the ceiling for later main-path work.

**Don't** do GPU vertex fetch (old Stage 4A) here. Vertex work is about 2.7 ms of the FIFO thread, and Phase 2 already parallelizes it.

---

## 6. Phase 3 — Render thread (~1–3 weeks)

**Target:** rf exec < 14 ms/frame.

### 3A. Texture change tracking (approach chosen by D2)
- **If "fix write-watch":** re-implement `TEX_WW` with the bug from D2 fixed. Per texture, store the write-watch generation at hash time; skip the hash when no page in its range was written since. `TEX_WW_CHECK=1` hashes anyway and reports skipped-but-changed textures (**must be 0**).
- **If "VEH":** port `vm_watch.c` (`PAGE_READONLY` + vectored exception handler, per-page dirty epoch) for texture ranges only. Every host-side writer into guest memory must call `vm_note_write()` first, or kernel reads fail with `ERROR_NOACCESS`. That includes `sys_fs`, `cellFs`, `FIOS_HLE`, `cellSaveData`, and any other `ReadFile` into guest memory; **grep for every `ReadFile`/`memcpy` into `vm_base`**. `VM_WATCH_VERIFY=1` cross-checks against hashing.
- **Expected:** most of the ~7 ms `tex` cost removed, and the `TEXCS` worker threads freed.

### 3B. Parallel command-list recording (only if rf exec is still > 14 ms after 3A)
- This is the hardest task in the plan, because the backend has about 330 file-level statics.
- **First step (its own branch):** make a list of every piece of global state touched while recording a draw, and move it into a `RecordCtx` struct passed explicitly. No behaviour change, no perf claim; verified by an identical `[FRAMESIG]` and a clean CHECK run of Phase 2.
- **Second step:** record K slices (`RF_LISTS=2..4`) onto separate command lists. Slices are split only at render-target/barrier boundaries, or with barriers duplicated correctly. Each slice gets its own descriptor sub-heap range. Submit with one `ExecuteCommandLists(K, ...)` in order.
- Verification: in addition to `[FRAMESIG]`, add a debug hotkey/env `RF_DUMP_FRAME=<n>` that saves the back-buffer to PNG. Compare `RF_LISTS=1` vs `RF_LISTS=4` dumps of the same paused scene; they must be pixel-identical.

---

## 7. Phase 4 — Main thread + SPU wait (path chosen by D1)

Re-run the bench first. Only start this phase if `[RFBOUND]` now shows mostly main-bound frames.

### Path A — scheduling (D1 says latency/idle-poll dominates)
- Targeted wake-ups for `w6` when its queue line changes (look at `ps3_spurs_kick_wid`, `TASKWAIT_EVENT`, `v221a`).
- Lane placement so `w6` lanes don't share physical cores with the FIFO/render threads (5800X3D: 8 cores / 16 threads).
- Check audio after every change in this path. This is exactly where `lim=12` and `INST1_NAP` broke audio before.

### Path B — compute (D1 says SPU exec dominates)
- Port `soyjxck/ps3recomp` `tools/spu_regions.py` + `runtime/spu/spu_region.h` + its tests, **for the 3 hot w6 job modules only** (`jobmod_50f371dc382d`, `jobmod_2e6aac472eee`, `jobmod_e8de8458194f`).
- `SPU_REGIONS_CHECK=1` runs both versions on the same inputs (copy of local store + registers) and compares the outputs bit-for-bit, including float rounding (FTZ/DAZ/round-toward-zero via MXCSR).
- Also seed the missing indirect entries behind `[spu-miss]` for ovl 203/209 (`jobmods_extra_map.json`), with the before/after miss counts.

---

## 8. Phase 5 — Optional, only with the user's explicit go-ahead
- Native C++ replacements of hot PPU game functions (`func_00287058` etc.), with a `*_CHECK=1` validator, following `dod3-recomp`'s `src/patches/*_native.cpp` pattern.
- PPU stack-frame promotion (`ppu_frame_locals.py`). This needs a full 15-minute rebuild per iteration plus a new PGO profile. Low priority.

---

## 9. Reporting format (every time you stop for the user)

```
## Status: <phase/step> — <DONE | NEEDS USER RUN | BLOCKED | FAILED>
Branch: perf/...   Commits: <hashes>
What changed: <2–4 lines>
How to test: <exact cmd file / env vars / route section / what to send back>
Results (from bench_analyze.py, same-run A/B):
  | metric | OFF | ON | delta |
  CHECK mismatches: <n>   Audio health: <ok / details>
Noise floor: <x%>   Verdict: PASS / FAIL
Next step I propose: <one line>, or the question I need answered
```

Update `OPTIMIZATION_LOG.md` after each step. Use separate sections for kept, reverted (with the reason), and diagnostics. Don't mark something "verified" unless it has analyzer output.

---

## 10. Realistic expectations
- Phase 0+1: about 1–2 weeks including user runs. This produces no FPS, only decisions.
- Phase 2: up to about +8% on the current-area reference. Phase 3: about +5–15% more once the FIFO thread is no longer the limit. Phase 4: depends on D1.
- Phase 2 and Phase 4 each have a low ceiling alone (about +8% and +5%) because the main path and the FIFO walk are nearly balanced (section 2). Their gains compound only when both are done. Don't judge either phase as a failure only because its standalone gain is small.
- 60 FPS at `LOD_CLASS_SCALE=1.5` is a stretch goal, not a promise. A solid 50+ with clean audio would be a success. D4 tells the user what lowering draw distance would buy instead.
