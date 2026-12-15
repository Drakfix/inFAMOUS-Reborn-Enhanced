# Diagnostic D2: Texture Churn and `TEX_WW` Miss Root Cause (`TEXCHURN`)

**Capture:** `infamous-recomp/bench-runs/20261215-155930-w3q5yi2s.zip` (`Bench inFamous.cmd --diag`, two runs, 305 s and 309 s, `LOD_CLASS_SCALE=1.5`, instruments ON in Phase 1 only).  
**Analyzer:** `python -I tools/bench_analyze.py bench-1.err.log bench-2.err.log`

---

## 1. Accounting and Overhead Checks

| Check | Run 1 | Run 2 | Pooled | Status |
|---|---:|---:|---:|---|
| `RFBOUND Render thread exec` OFF vs ON | 9.20 vs 8.98 ms | 8.92 vs 8.92 ms | 9.06 vs 8.95 ms | **-0.11 ms** (`TEXCHURN` overhead negligible) |
| Combined `--diag` paired FPS delta (ON vs OFF) | -7.57% | -7.96% | -7.77% | **> 3% combined cost** (from `FIFOPROF`; does not affect `TEXCHURN` counts) |
| Audio health / CHECK mismatches | Within tolerance / 0 | Within tolerance / 0 | Within tolerance / 0 | **PASS** (0 underrun pads) |

`TEXCHURN` is a pure counter + shadow read-only check on the render/TEXCS path; it does not enroll pages, clear write-watch state, or alter cache decisions.

---

## 2. Analyzer Breakdown (`[TEXCHURN]`, Phase 1)

| Metric (textures/frame) | Run 1 | Run 2 | Pooled | Share of hashed (781.84) |
|---|---:|---:|---:|---:|
| **Hashed total (`hashed`)** | 780.39 | 783.33 | **781.84** | **100.00%** |
| **Checksum unchanged (`unchanged`)** | 776.52 | 778.27 | **777.38** | **99.43%** |
| **Checksum changed (`changed`)** | 1.89 | 2.41 | **2.15** | **0.27%** |
| **Fresh uploads (`fresh`)** | 1.98 | 2.64 | **2.30** | **0.29%** |
| Unused prefetches (`unused`) | 0.00 | 0.01 | 0.01 | 0.00% |
| **Eligible unchanged upper bound (`potential`)** | 773.82 | 775.23 | **774.51** | **99.06%** |
| **Old `TEX_WW` skip pass (`valid`)** | 17.62 | 17.12 | **17.37** | **2.22%** (2.24% of potential) |
| **Old `TEX_WW` stale epoch (`stale_epoch`)** | 7.55 | 1.69 | **4.66** | **0.60%** |

---

## 3. Root Cause of the Old `TEX_WW` Miss Rate

1. **Textures are 99.43% static frame-to-frame.** Out of 781.84 textures hashed per frame, **777.38 (99.43%) have identical checksums**, only **2.15 (0.27%) actually changed**, and **2.30 (0.29%)** are fresh uploads. Genuine texture churn is negligible.
2. **Why `064f6c4`'s `TEX_WW` skipped only ~2.2% (29/1,041 in the old log, 17.37/781.84 in this shadow check):**
   - **Shared vertex tracker coverage & 1 MB chunk granularity:** Commit `064f6c4` piggybacked on the vertex `MEM_WRITE_WATCH` tracker (`VC_WW`). In the shadow check (which uses only pages already covered by `VC_WW`), 97.2% of unchanged textures are outside the covered/clean set (`774.51` potential vs. `17.37` valid + `4.66` stale_epoch). When `064f6c4` enrolled texture 1 MB chunks into `VC_WW`, it tripled polled memory (`70 MB -> 225 MB`), making each async `GetWriteWatch` walk much slower and causing 1 MB texture chunks to collide with nearby dynamic guest writes.
   - **Async epoch lag & strict equality:** `064f6c4` required `s_ww_done == s_ww_epoch` and `s_ww_gen >= tex_stamp`, while stamping verified textures with `next_gen`. Because the FIFO advances `s_ww_epoch` at drain entry and sync points while the async write-watch worker finishes its slower 225 MB walk behind the FIFO, `s_ww_done` frequently lagged `s_ww_epoch` and freshly stamped textures had to wait an extra poll cycle.

---

## 4. Decision for Phase 3A

- **Choose "fix write-watch" (`TEX_WW` with texture-only ranges, its own epoch, and `TEX_WW_CHECK=1`),** per `PERF_PLAN.md` Section 4 ("if most are unchanged and the cause is fixable, Phase 3A is 'fix write-watch'").
- Why fix write-watch first (with **VEH `vm_watch.c` as the fallback**):
  - The measured miss causes are bookkeeping and tracker-sharing issues (`064f6c4` shared `VC_WW`'s 1 MB chunks and async epoch), not proof that texture pages share 4 KB pages with constantly written data.
  - Decoupling texture write-watch into texture-only ranges with its own write-watch epoch/generation (and verifying with `TEX_WW_CHECK=1` at **0 mismatches**) avoids the invasiveness of VEH (`vm_note_write()` on every host `ReadFile`/`memcpy` into `vm_base`).
  - **Fallback:** If `TEX_WW_CHECK=1` shows that misses still come from textures sharing pages with constantly written guest data, switch Phase 3A to VEH page-guard (`vm_watch.c`) with `VM_WATCH_VERIFY=1`.
- **Expected payoff:** Eliminates nearly all ~775 redundant texture checksums/frame (99% of `TEXCS` hashing work), freeing the 3 `TEXCS` worker threads and removing most of the ~7 ms `tex` cost on the heavy-street reference.
