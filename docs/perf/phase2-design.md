# Phase 2 Design Note: Parallel RSX FIFO Draw Prep (`DRAWPREP_MT`)

**Branch:** `perf/2-drawprep-mt` (branched from `perf/1-diag` at `38cb256`)  
**Scope:** Design note only (Step 2a). No C code changes in this commit.  
**References:** `PERF_PLAN.md` §§1, 5, 9 · `docs/perf/diag-3.md` · `docs/perf/phase1-decisions.md`

---

## 0. Current FIFO Draw Path & `FIFOPROF` Bucket Map

In `ps3recomp/libs/video/rsx_d3d12_backend.c` and `cellGcmSys.c`, `RSX_FIFO_SCOPE` maps the `19.35 ms/put` (`~17.2 ms` uninstrumented scripted / `23.9 ms` manual) FIFO walk into:

| Bucket | Raw Share | Primary Code Locations |
|---|---:|---|
| `FIFO_VERTEX` | **35.7%** | `d3d12_draw_indexed` (`rsx_d3d12_backend.c:16010–16092`: DCOAL chunking + `DrwRun` XXH3), `d3d12_draw_indexed_one` (`:15748–15853`), `vf_plan` (`:12696`), `drw_probe`/`drw_emit`/`drw_store` (`:15570–15657`), `read_guest_indices` (`:13301`), `vc_lookup`/`vc_store_list` (`:14805–15052`), `vib_build` (`:13236`) |
| `FIFO_METHOD` | **22.1%** | `cellGcmSys.c:1802` — FIFO packet decode, register state updates, method dispatch |
| `FIFO_RECORD` | **15.6%** | `d3d12_draw_indexed_one` (`:15893–15986`) — packing `D3D12DrawRecord` fields, 16-unit AVX2 `cur_texs[]` copy, RT/zeta/viewport capture |
| `FIFO_CONSTANTS` | **14.8%** | `vp_record_cb` (`:7466–7760+`) — `b1` FP slot staging (`FPCB_STAGE`, `fp_memo_match`/`FPR_FAST`, `fpsnap_get*`, `lod_sky_apply`, `glass_apply`), `VCB_DEDUP`, `b0` VP constant-run copies (`crun_start`/`crun_len`) + epilogue |
| `FIFO_OTHER` | **6.1%** | `cellGcmSys.c:2059` (NV406E semaphore spin), `render_frame` (`:12042`), `d3d12_draw_indexed_one` preamble (`:15715`) |
| `FIFO_PIPELINE` | **3.6%** | `vp_get_vs` (`:3441`), `samp_table_for_draw` (`:906`), PSO/SRV helper scopes |
| `FIFO_TEXTURE` | **2.1%** | `d3d12_bind_texture` (`:16111`) |

**Goal of Phase 2:** Split the FIFO walk into two stages:
1. **Sequential Decode (FIFO thread):** Decodes RSX methods, maintains `rsx_state` and `s_d3d.cur_texs[]`, resolves `vs_idx` (`vp_get_vs`), reserves output `draw_idx` and `s_ib_off` slots, performs O(1) `VCB_DEDUP` detection, and emits a compact by-value `DrawPrepSnap` into a per-frame ring.
2. **Parallel Prep (`DRAWPREP_THREADS` workers, `N = 3` default; `0` = inline on FIFO thread for Step 2b):** Takes contiguous chunks of `DrawPrepSnap`, executes `vertex` (index read, `DRW` / `VCACHE` lookup, `vc_ib_fill`, `vib_build`), `constants` (`vp_cb_mapped` + `vp_fpcb_mapped` + FP memo/snapshot), and `record` (`D3D12DrawRecord` population at `s_d3d.draws[snap.draw_idx]`), then drains before any guest-visible sync (`rsx_vtx_sync`) or frame publish (`render_frame`).

Non-indexed draws (`d3d12_draw_arrays`), immediate-mode draws (`st->imm_active`), `QUADS`, `PHASE_FIX` continuations (`:15884`), and clears (`d3d12_clear`) drain any pending worker batch and run on the existing FIFO-thread path unchanged.

---

## 1. Per-Draw Snapshot Struct (`DrawPrepSnap`) & Ring Sizing

Every field read by `vertex`, `constants`, and `record` prep is copied by value (or referenced via an immutable per-frame table index) so workers never read live `rsx_state` or `s_d3d.cur_texs[]`.

### 1.1 `DrawPrepSnap` Layout

| Group | Fields (copied by value) | Source in `rsx_commands.h` / `rsx_d3d12_backend.c` | Est. Size |
|---|---|---|---:|
| **Slot & Draw Identity** | `draw_idx`, `cb_slot`, `vcb_reuse_slot` (`UINT32_MAX` = write), `ib_off`, `primitive`, `first`, `count`, `nout`, `vs_idx`, `vpk`, `vb_stride`, `vf_plan_idx`, `const_arena_off`, `const_ncruns`, `flags` (`tex_bound`, `dlss_q`, `drw_runact`, `vc_cont_old`, `vc_merge_prev`, `frame_no`, `vp_parity`) | `d3d12_draw_indexed_one` (`:15736–15978`), `s_d3d.draw_count`, `s_ib_off`, `s_vpk` (`:934`) | 64 B |
| **RSX Register State** | `shader_program`, `shader_control`, `cull_face_enable`, `cull_face`, `front_face`, `depth_test_enable`, `depth_func`, `depth_mask`, `depth_bounds_enable`, `depth_bounds_min`, `depth_bounds_max`, `stencil_test_enable`, `stencil_func`, `stencil_ref`, `stencil_mask`, `stencil_wmask`, `stencil_op_{fail,zfail,zpass}`, `stencil2_enable`, `bstencil_*` (7 fields), `color_mask`, `color_mask_mrt`, `blend_enable`, `blend_sfactor`, `blend_dfactor`, `blend_equation`, `blend_enable_mrt`, `mrt_seen`, `alpha_test_enable`, `alpha_func`, `alpha_ref`, `surface_format`, `surface_color_offset[4]`, `surface_zeta_offset`, `surface_clip_w`, `surface_clip_h`, `color_target`, `viewport_{x,y,w,h}`, `viewport_scale[2]`, `viewport_offset[2]`, `clip_min`, `clip_max`, `begin_epoch`, `frequency_divider_op` | `rsx_state` (`rsx_commands.h:241–386`), read by `rsx_cull_key`, `rsx_blend_key`, `rsx_mrt_key`, `current_rt_off`, `rec_zeta`, `rec_zrange`, `vp_record_cb` | 208 B |
| **Index Info** | `index_array_offset`, `index_array_dma`, `drw_runih` (64-bit run hash when `DCOAL`/`DRW` run active) | `rsx_state` (`rsx_commands.h:343–344`), `s_drw_runih` (`:16042`) | 16 B |
| **Vertex Attributes** | Referenced via `vf_plan_idx` into per-frame immutable `DrawPrepVFPlan` table: `VFAttr vfa[16]` (mode, type, n, local, stride, off0, freq, def[4]) + `u32 vpk` + `u8 vf_ok` + `rsx_vertex_attrib` summary (for `s_vs_attr` capture if needed) | `vf_plan()` (`:12696`), `s_vfa[16]` (`:14832`), `rsx_state.vertex_attribs[16]` & `vertex_data4f[16][4]` (`rsx_commands.h:309–314`) | *(in `vf_plan_idx`)* |
| **VP Constants** | Referenced via `const_arena_off` + `const_ncruns` into per-frame immutable `const_arena` (only when `vcb_reuse_slot == UINT32_MAX`): packed `{u16 start, u16 len, float data[len * 4]}` from `VPVSEntry::crun_start`/`crun_len` (`:428–430`) and `st->vertex_constants[s]` (`rsx_commands.h:366`). If `crel` or `!cruns_ok`, copies full 512 vec4s (8,192 B). | `vp_record_cb` (`:7725–7760`) | *(in `const_arena`)* |
| **Bound Textures & Samplers** | `cur_texs[RSX_D3D_TEX_UNITS]` (16 units × 44 B = `off, raw, w, h, fmt, ctrl1, mips, cube, set, samp, zf`) + `samp_gen` | `s_d3d.cur_texs[16]` (`:575`, `_Static_assert` at `:15926`: 44 B each), `s_cur_samp_gen` (`:905`) | 708 B |
| **Padding / Alignment** | Pad to 64-byte cache-line multiple | — | 28 B |
| **Total `DrawPrepSnap`** | — | — | **1,024 B (1 KB)** |

### 1.2 Per-Frame Ring Sizing (16,384 Draws)

Workers always drain before `render_frame()` (`:12054`), so the snapshot ring is **single-buffered** (reused immediately after drain, not triple-buffered):

| Buffer | Capacity (16k draws) | Element / Average Size | Memory |
|---|---:|---:|---:|
| `DrawPrepSnap` ring | 16,384 draws (`s_max_draws`) | 1,024 B | **16.0 MB** |
| `DrawPrepVFPlan` table | 2,048 unique plans/frame | ~768 B | **1.5 MB** |
| `const_arena` (VP constant runs) | ~16,384 non-deduped draws × ~1 KB avg (grows or drains if full) | variable | **16.0 MB** |
| Per-worker scratch (`vlist`, `vib` HT, `tsb`) | `N <= 4` workers | ~2.5 MB / worker | **~10.0 MB** |
| **Total Phase 2 memory** | — | — | **~43.5 MB** |

*(Compare with `VCACHE_MB=1536`. If a single frame exceeds 16k draws, `frame_split_check()` at `:12167` already splits the batch; `drawprep_drain()` runs before the split.)*

---

## 2. Shared-State Inventory & Thread-Safety Design

Every mutable structure touched by `vertex`, `constants`, and `record` is inventoried below with its line citation and concurrency strategy (per `PERF_PLAN.md` §5.2):

| Shared State | Location | Touched By | Concurrency Strategy |
|---|---|---|---|
| **Vertex cache hash table & entries** (`s_vc_ht`, `s_vc_ent`, `s_vc_lru_*`, `s_vc_tomb`, `s_vc_uniq`, `vc_alloc`) | `:14274–14275`, `:14909–15025` | `vc_lookup`, `drw_probe`, `drw_emit`, `vc_store_list` | **Read-mostly lookup + per-worker miss/insert queue merged on FIFO thread at drain.** On hits (~90%+ of draws), workers only read `s_vc_ht` / `s_vc_ent` and stamp `s_vc_ent[e].last = frame_no` (idempotent 32-bit store; exact LRU relink deferred or skipped on worker hits — `vc_lru_exact()` is off by default; if enabled, deferred to merge). On misses, worker converts vertices into its own upload slice and pushes a `VcMissItem` to its private queue; FIFO thread runs `vc_alloc` + `vc_ht_insert` + `s_vc_cp[par]` append + `vc_ib_fill` in draw order at `drawprep_drain()`. |
| **`VC_FASTKEY` table** (`s_vc_fk[]`) & **`VC_WW` state** (`s_ww_epoch`, `s_ww_done`, `s_ww_g`, `s_ww_all`, `ww_region_clean`, `ww_mark_used`) | `:4132`, `:14434`, `:14876–14935` | `vc_lookup`, `drw_probe` | **Snapshot `wwok` / `s_ww_all` / `s_ww_g` once on FIFO thread before dispatch.** Workers perform read-only `ww_region_clean()` checks and read `s_vc_fk[]`. On a `VC_FASTKEY` slow-path miss, worker records `(ik, smp, full, lo[], len[], nr)` into its private queue; FIFO thread updates `s_vc_fk[slot]` and calls `ww_mark_used()` at drain. |
| **`DRW` replay memo** (`s_drw[]`, `s_drwr[]`, `s_seq[]`) | `:15570–15657`, `:16031–16091` | `drw_probe`, `drw_emit`, `drw_store`, `d3d12_draw_indexed` | `DrwRun` (`s_drwr[]`) stays on FIFO thread inside `d3d12_draw_indexed` (runs once per coalesced run, not per chunk). `s_drw[]` is read-only on workers during `drw_probe`/`drw_emit`; `drw_store` runs on FIFO thread during miss merge (only on `DRW` misses, <10% of draws). `s_seq[]` look-ahead prefetch is made per-worker or skipped on workers. |
| **Index upload buffer** (`s_ib_map[par]`, `s_ib_off`) | `:15765`, `:15795`, `:15815` | `drw_emit`, `vc_lookup`, `vib_build` | **Sequential pre-reservation on FIFO thread.** Before emitting `DrawPrepSnap`, FIFO thread reserves `ib_off = s_ib_off; s_ib_off += nout * 4u;` so each worker writes disjoint slices `s_ib_map[par] + snap.ib_off` with zero synchronization. |
| **Vertex upload buffer & chunks** (`s_vpc_res[par][c]`, `s_d3d.vp_vb_offset`, `s_vc_cp[par][]`, `s_vc_ncp[par]`) | `:938`, `:15002–15021`, `:15833–15838` | `vc_lookup` miss, `vib_build`, `vc_store_list` | **Per-worker sub-allocation** from a dedicated per-worker upload slice (or pre-reserved chunk per worker in `s_vpc_res[par]`). Workers write converted vertices into their own slice and record `{chunk, src_off, bytes}` in their private `VcMissItem` / draw record; FIFO thread appends `VcCopy` entries into `s_vc_cp[par]` during drain. |
| **`vib_build` dedup hash table & scratch** (`s_vht_key`, `s_vht_val`, `s_vht_gen`, `s_vht_g`, `s_va_uniq`, `vlist_get`/`vlist_tmp_get`) | `:13261–13289`, `:15762–15763` | `vib_build`, `d3d12_draw_indexed_one` | **Per-worker private buffers** inside `DrawPrepWorkerCtx` (zero sharing, zero locks). |
| **VP shader cache** (`s_d3d.vp_vs[]`, `s_d3d.vp_vs_n`, `s_vs_attr[][]`, `s_vsattr_chg`) | `:436–445`, `:3441`, `:7477–7486` | `vp_get_vs`, `vp_record_cb` | **Stays on FIFO thread.** `vp_get_vs()` runs once per draw during decode (already cached by microcode hash; may compile HLSL on cold miss) and passes `vs_idx` + `VPVSEntry` run metadata into `DrawPrepSnap`. `s_vs_attr` debug capture update (`:7477`) also stays on FIFO thread (runs only on attribute change). |
| **VP constant staging ring (`b0`)** (`s_d3d.vp_cb_mapped`, `VCB_DEDUP` statics `s_vcb_*`) | `:559–560`, `:7677–7760` | `vp_record_cb` | **`VCB_DEDUP` check stays O(1) on FIFO thread** (`:7695–7715`), setting `snap.vcb_reuse_slot` on hits. On misses, each worker writes its own disjoint slot `vp_cb_mapped + (par * s_max_draws + snap.cb_slot) * VP_CB_STRIDE` from `const_arena[snap.const_arena_off]`. Zero lock contention. |
| **FP constant staging ring (`b1`)** (`s_d3d.vp_fpcb_mapped`, `FPCB_STAGE` statics `s_fl*`) | `:561–562`, `:7496–7667` | `vp_record_cb` | **Disjoint per-draw slot + thread-local `FPCB_STAGE` dedup.** Each worker writes `vp_fpcb_mapped + (par * s_max_draws + snap.cb_slot) * VP_FPCB_STRIDE` and keeps a thread-local `tls_fl` for within-chunk identical-slot reuse (`dr->fcb_slot`). |
| **FP memo (`s_fpm[512]`) & FP ucode snapshot arena (`s_fpsnap`, `s_fpsc[1024]`)** | `:4191–4269`, `:7553–7624` | `vp_record_cb` | **Read-mostly `s_fpm[]` + per-worker `s_fpsnap` sub-arena.** Workers read `s_fpm[]` on `FPR_FAST` / `fp_memo_match` hits (no mutation). On a `s_fpm[]` miss (rare after warmup), worker runs `fp_fill_consts` + copies ucode into its own `fpsnap` sub-slice (`FPSNAP_BYTES / (N+1)`) and queues an `FpMemoMiss` for FIFO thread merge at drain. `fpsnap_get_known` hit checks a per-worker small hash table (`tls_fpsc`) so there is zero lock contention on `s_fpsnap_used`. |
| **Sampler table heap & cache** (`s_d3d.samp_heap`, `samp_table_for_draw`, `s_std_*`) | `:540`, `:906–924` | `d3d12_draw_indexed_one` (`:15981`) | **Stays on FIFO thread (post-drain pass).** `samp_table_for_draw` needs `dr->fp_tex_mask` (produced by `vp_record_cb`) and may create a D3D12 sampler table on miss. Running a tight post-drain loop on the FIFO thread for draws in the batch (using `snap.cur_texs[]` + `dr->fp_tex_mask`, hitting the 1-entry `s_std_*` cache on ~99% of draws) avoids any D3D12 heap locking and costs <0.2 ms/frame. |
| **Descriptor / SRV heap slots** (`s_d3d.srv_heap`, `s_dsrv_base`, `s_srvsh[]`) | `:382`, `:8246–8247`, `:10227` | Render thread (`render_frame_exec`) only | **Not touched by FIFO draw prep.** Written exclusively by the render thread after `render_frame()` handoff. |
| **Statistics counters** (`s_vc_hits`, `s_vc_miss`, `s_drw_hit`, `s_fpm_hit`, `s_perf_vtx`, etc.) | `:14435`, `:15024`, `:15630`, `:7575` | All prep helpers | **Per-worker counters in `DrawPrepWorkerCtx`**, summed into globals on the FIFO thread at `drawprep_drain()`. Zero atomic bouncing. |

### 2.1 What Must Stay on the FIFO Thread & Restated Parallel Share

Items staying on the FIFO thread:
- `FIFO_METHOD` (`22.1%`), `FIFO_OTHER` (`6.1%`), `FIFO_TEXTURE` (`2.1%`), `FIFO_PIPELINE` (`3.6%`: `vp_get_vs` + post-drain `samp_table_for_draw`) = **33.9%**.
- **New sequential overhead inside `vertex`/`constants`/`record`:** slot & IB pre-reservation, `DCOAL`/`DrwRun` run hashing, O(1) `VCB_DEDUP` + `const_arena` copy on misses, and drain-time miss merges (`vc_alloc`/`vc_ht_insert`/`drw_store`/`s_fpm` miss updates). Estimated **~4–6%** of FIFO walk.

**Restated realistic parallel share:** **~60% (range 57%–62%)** of the FIFO walk moves to workers — cleanly between the **50.5%** conservative floor and **66.1%** full-share ceiling (well above the 50.5% Rule 8 stop threshold).

---

## 3. Draw Ordering, Drain Boundaries & Interaction with Existing Async Paths

### 3.1 Preserving Exact Draw Order
- The FIFO thread assigns `snap.draw_idx = s_d3d.draw_count++` and `snap.ib_off = s_ib_off; s_ib_off += nout * 4u;` **in exact RSX FIFO order**.
- Workers claim contiguous chunks (e.g. 16 draws per chunk via an atomic `next_chunk` cursor) and write directly to `s_d3d.draws[snap.draw_idx]`, `s_ib_map[par] + snap.ib_off`, `vp_cb_mapped[snap.cb_slot]`, and `vp_fpcb_mapped[snap.cb_slot]`.
- Because every output slot is pre-indexed by `draw_idx`, **draw order in `s_d3d.draws[0..draw_count-1]` is strictly invariant** regardless of worker completion order.

### 3.2 Drain Points & Synchronization
`drawprep_drain()` runs on the FIFO thread, helps execute any remaining chunks (work-stealing so the FIFO thread never sits idle), waits for all in-flight workers to complete, then runs the ordered merge pass (VC miss inserts + `VcCopy` appends, `DRW`/`VC_FASTKEY`/`FpMemo` miss updates, `samp_table_for_draw`, and counter accumulation).

`drawprep_drain()` is invoked at:
1. **`rsx_vtx_sync()` (`rsx_d3d12_backend.c:13188`)** — called by:
   - `cellGcmSys.c:2057` (NV406E semaphore release `0x6C`, ~290×/frame);
   - `cellGcmSys.c:1086` (`gcm_2d_method` 2D blits/transfers);
   - `rsx_d3d12_backend.c:12054` (`render_frame()` before handing the frame to `s_rf_thread`);
   - `rsx_d3d12_backend.c:12517` (VB rewind).
   This guarantees workers **never read guest `vm_base` memory after a guest-visible semaphore release or 2D overwrite**, and guarantees all `D3D12DrawRecord` / IB / CB / `VcCopy` writes are complete before `render_frame()` publishes to the render thread.
2. **Inline fallback boundaries:** before any `d3d12_clear`, `d3d12_draw_arrays`, `imm_active` draw, `QUADS` draw, `PHASE_FIX` retry, or `frame_split_check()` mid-frame flush (`:12167`), and if `DrawPrepSnap` or `const_arena` approaches capacity.
3. **Small-batch threshold:** if fewer than `DRAWPREP_MIN_BATCH` (default `8`) draws are queued when a drain arrives (e.g. tiny post-process passes between semaphores), the FIFO thread executes them inline with zero worker wake overhead.

### 3.3 Interaction with Existing Async Paths

| Existing Feature | Current Behavior | Interaction with `DRAWPREP_MT` |
|---|---|---|
| **`RF_ASYNC=1` + `RF_TRIPLE=1`** (`:12012–12125`) | Render thread (`s_rf_thread`) consumes `s_draw_buf[s_rf_parity]` while FIFO records into frame `N-2`'s triple-buffered `vp_parity`. | **Clean separation.** Draw-prep workers only touch the active recording `vp_parity` and drain inside `rsx_vtx_sync()` at `render_frame():12054` before `SetEvent(s_rf_go_ev)`. |
| **`RF_EARLY=1`** (`:5527`, `:9673–9705`) | Render thread runs its descriptor/texture prepass before waiting on the previous frame's GPU fence, using alternating halves of `s_dsrv_base` and `s_tring`. | **No conflict.** `RF_EARLY` operates strictly inside `render_frame_exec()` on the render thread after handoff. |
| **`VTX_ASYNC=3`** (`:13093–13222`) | 3 worker threads convert vertices (`va_submit`) on `VCACHE` misses (`:15013`) and `vib_build` (`:13253`, `:13289`) when `span >= 64`. Idle on `VCACHE`/`DRW` hits. | **Avoid nested thread contention.** When `DRAWPREP_MT=1` and `DRAWPREP_THREADS > 0`, draw-prep workers convert vertices directly (`read_vp_vertex_fast_p`) on their own thread instead of calling `va_submit()` (eliminating double-dispatch and `s_va_*` contention). `VTX_ASYNC` remains active for non-indexed `d3d12_draw_arrays` fallback draws. |
| **`VC_ASYNC`** (`:15155`) | Default **OFF** (`v193`, regressed due to ~290 drains/frame). | Mutually exclusive with `DRAWPREP_MT`: `DRAWPREP_MT=1` forces `vcw_active() == 0` so there is no competing single-worker VCACHE thread. |
| **`GCM_FIFO_DIRECT=1`** (`cellGcmSys.c:2122`) | Fast direct-mapped FIFO argument reads during sequential decode (`FIFO_METHOD`). | **Fully orthogonal.** Continues accelerating the sequential decode stage on the FIFO thread. |

---

## 4. `DRAWPREP_MT_CHECK=1` Verification Plan

When `DRAWPREP_MT_CHECK=1`, for every draw in the batch we run **both** the legacy serial path (into a shadow `D3D12DrawRecord` + shadow CB/IB checks) and the new `DRAWPREP_MT` path, then compare the resulting `D3D12DrawRecord` with `memcmp` (zeroing excluded fields on both copies first) and report any discrepancy to stderr as `[DRAWPREP_MT-CHECK] mismatch draw=%u field=...`.

### `D3D12DrawRecord` (`:158–254`) Fields Excluded from Raw `memcmp`

| Field(s) | Line | Why Excluded | What CHECK Verifies Instead |
|---|---:|---|---|
| `fp_uc` | `:173` | Pointer into `s_fpsnap` vs. per-worker `fpsnap` sub-arena (different host addresses for identical bytes). | `fp_uh` (`:174`, included in `memcmp`) + byte-for-byte `memcmp(old.fp_uc, new.fp_uc, len)` when both non-NULL. |
| `fcb_slot` | `:219` | Under `DRAWPREP_THREADS > 0`, `FPCB_STAGE` deduplicates within each worker's chunk instead of globally across the frame, so the slot index can differ. *(Included in `memcmp` when `THREADS=0`.)* | Byte-for-byte `memcmp` of the active ranges (`[0..20+kwords)` and `[280..284)`) at `vp_fpcb_mapped[old.fcb_slot]` vs. `vp_fpcb_mapped[new.fcb_slot]`. |
| `vb_byte_offset`, `vb_chunk` | `:159`, `:221` | On `VCACHE` misses / uncached `vib_build` draws under `THREADS > 0`, worker sub-allocation places vertices at a different upload offset/chunk than the serial bump pointer. *(On `VCACHE`/`DRW` hits, `vb_chunk == VC_CHUNK_ID` and `vb_byte_offset == 0` match identically; on `THREADS=0`, all draws match.)* | `vertex_count` (`:160`), `vb_stride` (`:222`), and `memcmp` of the emitted vertex bytes at each offset. |
| `tex_rt[16]`, `rt_slot`, `mrt_slot[3]`, `zsamp_zs`, `zsamp_rt`, `shz[4]`, `srv_src`, `srv_src_frame`, `pso_memo`, `pso_memo_frame` | `:202`, `:228–235`, `:239–240` | Populated later by `render_frame_exec()` prepass on the render thread, not by FIFO draw prep (may hold stale values from a prior frame's `s_draw_buf[par]`). | Both shadow and live records are zero-initialized (with `tex_rt[] = -1`) before prep; `tex_rt[] == -1` is still verified. |
| `disp_off`, `clr_mask`, `clr_depth`, `clr_stencil`, `cc[4]` | `:225–227`, `:250` | Clear-only / display-op fields not written by `d3d12_draw_indexed_one` (stale from prior frame reuse). | Masked out for non-clear draws (`is_clear == 0`, which is itself checked). |

**All other fields** — including `vertex_count`, `topology`, `textured`, `is_vp`, `fp_addr`, `fp_exp32`, `alpha_ctl`, `begin_epoch`, `sref`, `zmin/zmax`, `dbmin/dbmax`, `ct`, `fp_uh`, `fp_code_hash`, `fp_const_count`, `fp_tex_mask`, `fp_meta_valid`, `cull`, `mrtk`, `cmask`, `tex[16]`, `tex_slot`, `samp_tbl`, `vs_idx`, `blend`, `blend_key`, `rt_off`, `cb_slot`, `vcb_slot`, `vb_stride`, `zeta_off/zw/zh`, `rt_mrt[3]`, `rt_w/rt_h`, `rt_fmt`, `vp_x/y/w/h`, `is_clear`, `ib_off`, `index_count`, `ib_stamp` — are compared **bit-for-bit**, plus `memcmp` of `ib_off` index bytes and `vcb_slot` VP constant bytes. **Gate:** `0` mismatches required before any perf A/B counts (`PERF_PLAN.md` Rule 4).

---

## 5. Gates, Env Vars & Module Structure

Per `PERF_PLAN.md` Rules 2 and 9:
- **New files** (keeping `rsx_d3d12_backend.c` mergeable with upstream):
  - `ps3recomp/libs/video/rsx_drawprep_mt.h` — public structs (`DrawPrepSnap`, `DrawPrepVFPlan`, `DrawPrepWorkerCtx`), env-var gates, and entry points (`rsx_drawprep_init`, `rsx_drawprep_enqueue`, `rsx_drawprep_drain`, `rsx_drawprep_active`).
  - `ps3recomp/libs/video/rsx_drawprep_mt.c` — snapshot ring, constant arena, worker pool, chunk scheduler, contention timing, and `DRAWPREP_MT_CHECK` comparator.
  - Minimal hooks in `rsx_d3d12_backend.c` (at `d3d12_draw_indexed_one`, `rsx_vtx_sync`, `render_frame`, and fallback boundaries) exposing only the small helper callbacks needed by `rsx_drawprep_mt.c`. Note: `dp_exec_snap` keeps a parallel-ready copy of the indexed vertex/record path (so it reads only from `DrawPrepSnap` rather than live `rsx_state`); the legacy-oracle `DRAWPREP_MT_CHECK=1` (`legacy_fill_draw_record` + `vp_record_fpcb_core` + guest vertex/FP-ucode hashing) locks both paths together so any drift is caught immediately.
- **Env vars (all default OFF in C):**
  - `DRAWPREP_MT=0|1` (default `0`): master enable.
  - `DRAWPREP_MT_PHASE=0|1` (default unset = all phases when `DRAWPREP_MT=1`): enables only when `(g_ab_phase & 1) == phase` for in-run A/B.
  - `DRAWPREP_THREADS=0..4` (default `3` when `DRAWPREP_MT=1`; `0` = Step 2b single-thread split on the FIFO thread).
  - `DRAWPREP_MT_CHECK=0|1` (default `0`): side-by-side serial vs. parallel `D3D12DrawRecord` + IB/CB validation.
  - `DRAWPREP_MIN_BATCH` (default `8`): minimum queued draws before waking workers at a sync boundary.

---

## 6. Expected Gain & Contention Budget

Using the restated realistic parallel share (**~60%**, bounded by the **50.5%** conservative and **66.1%** full-share cases from `docs/perf/diag-3.md` §3) with `DRAWPREP_THREADS=3` and 15% snapshot/merge overhead:

| Case | Parallel Share | Scripted Route (17.2 ms base) | Manual Reference (23.9 ms base) |
|---|---:|---:|---:|
| Conservative bound (`vertex + constants`) | 50.5% | ~11.8 ms | ~16.4 ms |
| **Realistic design target (this note)** | **~60.0%** | **~10.8 ms** | **~15.1 ms** (~13.5 ms at `N=4`) |
| Full-share bound (`vertex + constants + record`) | 66.1% | ~10.2 ms | ~14.2 ms |

- **Standalone FPS ceiling:** Removing the `1.54–1.95 ms` (scripted) / `2.0 ms` (manual) main-thread fence wait caps Phase 2's standalone FPS gain at **~+8% manual** (~39.7 → ~43 FPS) and **~+9% scripted** (~53.6 → ~58.5 FPS), after which the main path (`~23 ms` manual / `~16.5–17.1 ms` scripted) becomes the limit. The primary payoff is breaking the 23.9 ms FIFO wall so Phase 4 main-path work can compound.
- **Contention budget (`PERF_PLAN.md` §5.2):** Total worker wait + drain-merge + lock/cache contention must stay **< 1.0 ms/frame** (instrumented via `[DRAWPREP_MT]` telemetry every 600 frames when `PS3_TELEM=1`). If contention exceeds `1.0 ms/frame`, redesign before tuning.

---

## 7. Drain Cost, Thread Budget & Step 2b Go/No-Go Addendum

### 7.1 Worker Reuse & Thread Budget (Zero Net New Threads)
The process already runs **13 SPURS lanes, 3 `TEXCS` workers, 3 `VTX_ASYNC` workers, 1 render thread, 1 FIFO thread, 1 main thread, and 1 audio thread** (23 hot threads on an 8C/16T CPU). Adding 3 more spinning workers risks starving the main path (half of the balanced pipeline).

Instead of spawning a separate pool, Step 2c will **reuse/replace the existing `VTX_ASYNC=3` worker pool** (`rsx_d3d12_backend.c:13093–13222`):
- **Thread count:** **Before:** 3 `VTX_ASYNC` workers (+ 20 other hot threads = 23). **After:** 3 shared `VTX_ASYNC`/`DRAWPREP_MT` workers (**+0 net new threads**; when `DRAWPREP_MT=1` and `DRAWPREP_THREADS > 0`, draw-prep workers convert vertices inline on misses rather than re-queuing to `VTX_ASYNC`).
- **Wake & spin strategy:** Follows `va_thread` (`:13135–13151`) and `VTX_ASYNC_LEAN` (`:13093–13134`), which already survives ~290 `rsx_vtx_sync()` drains/frame cleanly (unlike `VC_ASYNC`'s single sleeping worker):
  - Workers claim work via an atomic chunk cursor, chain-wake sleeping peers only when more chunks remain (`SetEvent`), spin for a short lean window (`~200` `YieldProcessor()` pauses, tunable) before `WaitForSingleObject(..., 2)`, and the **FIFO thread actively helps execute remaining chunks** inside `drawprep_drain()` (same pattern as `rsx_vtx_sync():13195`).
  - Batches smaller than `DRAWPREP_MIN_BATCH` (default `8`) execute inline on the FIFO thread with zero worker wake-up.

### 7.2 Step 2b Telemetry (`[DRAWPREP_MT]`)
Printed every 600 frames when `PS3_TELEM=1`, tagged by A/B phase (`phase=0|1`), and parsed by `tools/bench_analyze.py`:
- **drains/frame** (`rsx_vtx_sync` + fallback drains);
- **draws-per-drain histogram** (`1`, `2–7`, `8–15`, `16–63`, `64+`) and **median draws/drain**;
- **share of draws in batches ≥ `DRAWPREP_MIN_BATCH`** (%);
- **snapshot bytes/frame** (`DrawPrepSnap` + `DrawPrepVFPlan` + `const_arena`);
- **full 8 KB constant copies/frame** (frequency of `crel || !cruns_ok` fallback);
- **FIFO-thread ms/frame spent on snapshot emission** (QPC-timed);
- *(Step 2c adds:)* worker wait/merge contention ms/frame and duplicate-miss conversions/frame.

### 7.3 Go/No-Go Rule for Step 2c
Decided directly from the Step 2b `[DRAWPREP_MT]` counters before writing worker-pool code:
- **Stop and report before 2c** if **median draws/drain < 16** OR **the share of draws in batches ≥ `DRAWPREP_MIN_BATCH` is < 60%**.
- If triggered, propose an adjusted strategy (for example, only dispatching workers on epochs above a size threshold, or identifying which sync sites split the main geometry pass).

### 7.4 Duplicate Misses Within a Batch
Two draws in the same parallel batch can miss `VCACHE` on identical vertex data (where draw 2 would have hit draw 1's insert serially). Both workers convert into their private upload slices and enqueue a `VcMissItem`. During the ordered merge in `drawprep_drain()`:
- Before calling `vc_alloc()` / `vc_ht_insert()`, the FIFO thread **re-probes `vc_find(item.key)`**.
- If an earlier draw in the same batch already inserted `item.key`, the merge **deduplicates by key**: it discards the duplicate `VcCopy`, reuses the existing cache slot, and fills draw 2's `ib[]` against that slot.
- Duplicate conversions are counted in `[DRAWPREP_MT]` telemetry (`dup_miss`) so their cost is visible.

### 7.5 Snapshot Trimming (`cur_texs` Interning)
`cur_texs[16]` accounts for 708 B of the 1,024 B `DrawPrepSnap`. If Step 2b's `snapshot bytes/frame` and `snapshot emission ms/frame` show measurable copy overhead, we can intern `cur_texs[16]` into a per-frame table indexed by `s_cur_tex_gen` (just like `vf_plan`), shrinking `DrawPrepSnap` from ~1,024 B to **~320 B**. Decide after measuring the Step 2b counters.

