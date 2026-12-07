# inFAMOUS Reborn Enhanced — Architectural Overhaul Roadmap (55–60 FPS Target)

This document breaks down why `inFAMOUSreborn` currently stalls at **32–40 FPS** in open city streets on a Ryzen 7 5800X3D + RTX 4060, what higher-performing PS3 static recompilations do structurally differently, and the concrete **4-stage overhaul** required to break all three CPU bottlenecks together.

---

## 1. Benchmark Comparison: What Other PS3 Recomps Actually Do

Researching the source trees and technical docs of **`soyjxck/dod3-recomp`** (and its `soyjxck/ps3recomp` fork), **`irnutsmurt/Cubic.Heroes`**, and **`otavix010/gow-ascension-pc`** shows that none of them reached 60 FPS from generic PPU/SPU/RSX lifting alone:

| Project | Renderer / FIFO Architecture | SPU Handling | Hot PPU / Game Code | Texture & Dirty-Memory Tracking |
| :--- | :--- | :--- | :--- | :--- |
| **`irnutsmurt/Cubic.Heroes`** (*3D Dot Game Heroes*) | **Bypassed RSX/GCM completely.** Native Vulkan renderer driven directly by high-level game draw data; shaders pre-translated to SPIR-V. | **Zero SPU execution.** Physics (Bullet 2.74), collision, water, cloth, and decompression replaced by native C++. | Replaced middleware (OpenAL Soft audio, FFmpeg video) and game bottlenecks in native C++. | Direct native textures (no RSX DRAM checksums). |
| **`soyjxck/dod3-recomp`** (*Drakengard 3*, same `ps3recomp` base) | `rsx_d3d12_engine` / Vulkan / Metal + disk pipeline/DXBC cache. | **Whole-function SPU region compiler** (`spu_regions.py` + `spu_region.h`): full SPU functions compiled as 1 C function with locals + hardware FTZ/DAZ/RTZ rounding (**2–5× faster**), plus `--native-hook` C fast paths for LZF & MultiStream DSP. | Hot UE3 bottlenecks (`func_00EE6538` GC parallelized on 8 threads, collision tree walk, archive serialization, `ppu_frame_locals.py`) rewritten with runtime `*_CHECK=1` parity validators. | **OS Page-Fault Write-Watch (`vm_watch.c`):** `PAGE_READONLY` + Vectored Exception Handler (VEH) marks dirty 4 KB pages once on write — static textures pay **zero CPU hash cost**. |
| **`otavix010/gow-ascension-pc`** (*God of War: Ascension*) | Multi-optimization RSX D3D12 backend: byte-swapped **raw big-endian vertices read directly by GPU shaders** (no CPU vertex float conversion), no intermediate segment tables. | **Hand-written AVX2/AVX-512 C kernels** (`port/edge/fn_*.h`) replacing hot EDGE geometry/cull loops + EDGE lighting moved to GPU. | PPU optimization + **16T physical-core pinning** (+8.3% on 16T Zen 5; measured at 60–69 FPS on Ryzen 9800X3D AVX-512). | Clean-page texture hashing + disk PSO library. |
| **`inFAMOUS Reborn Enhanced` (Current State)** | Serial single-thread RSX FIFO walker (`d3d12_draw_indexed_one` + `vp_record_cb` = `27.3 ms`) + single-thread D3D12 command-list recorder (`20.6 ms`). | Block-split `spu_recomp_rc.c` with per-op `spu__xfq` clamps; ~105k/10s `ovl 203`/`209` interpreter fallbacks (`Play.err.log`). | `MEMLEAN=ALL` + `-march=znver3` + PGO, **without** `ppu_frame_locals` (every callee-saved register `r14–r31`, `f14–f31`, `lr`, and stack spill still hits guest RAM) and **without** native PPU hooks. | `VC_WW=1` (`GetWriteWatch`) for vertices only; `TEXCS` still hashes **~1,000 textures/frame** on CPU threads (`7.0 ms` on render thread). |

---

## 2. Current Bottleneck Architecture vs Overhaul Target

```mermaid
flowchart LR
    subgraph Current["Current: 3-Way 27 ms CPU Wall (32-40 FPS Open Streets)"]
        direction TB
        M1["PPU Main Thread: 15.6 ms lifted PPC + 12.0 ms SPU Wait = 27.6 ms"]
        F1["RSX FIFO Thread: 17k draws serialized + XXH3 + vb pack = 27.3 ms"]
        R1["D3D12 Render Thread: 1000 CPU tex hashes + 1 cmd list = 20.6 ms"]
        G1["RTX 4060 GPU: 6.5-9 ms busy (~70% idle)"]
    end
    subgraph Target["Overhaul Target: Parallel + Native (55-60 FPS at 1.5x LOD)"]
        direction TB
        M2["PPU Main Thread: Frame-Locals + Call Liveness -> ~10-11 ms + SPU Wait ~5 ms = 15-16 ms"]
        F2["Lightweight FIFO Snapshot -> 4-Worker Parallel Draw-Prep + 4 D3D12 CmdLists = ~6-9 ms"]
        R2["VEH Page-Guard Textures (0 CPU hashing) + Direct GPU ExecuteCommandLists(4)"]
        G2["RTX 4060 GPU: GPU Vertex/Attribute Fetch -> ~10-12 ms busy"]
    end
    Current -->|"Stages 1-4"| Target
```

Because **all three CPU walls sit at 20–27 ms simultaneously**, frame time equals $\max(\text{Main+SPU}, \text{FIFO}, \text{Render}) \approx 27.6\text{ ms}$. Improving only one wall leaves the other `27 ms` wall gating FPS — all three must be brought below `16.67 ms`.

---

## 3. Four-Stage Overhaul Plan

### Stage 1 — Whole-Function SPU Region Compiler + Eliminate Remaining SPU Interpreter Fallbacks
- **Root Problem Targeted:** Main thread spends **`12.0 ms/frame`** waiting on SPU `w6` world-cull (`jobmod_50f371dc382d`, `jobmod_2e6aac472eee`, `jobmod_e8de8458194f`), `pm_wwsjob`, plus **`105,920` interpreter hand-backs / 10 s** (`play.err.log`) dominated by `ovl 209` (`0x34CA8`, `0x35028`) and `ovl 203` (`0x03258`).
- **Concrete Implementation:**
  1. Port **`spu_regions.py`** + **`spu_region.h`** (`soyjxck/ps3recomp` architecture) into `ps3recomp/tools/` and `ps3recomp/runtime/spu/`, compiling whole SPU functions from entry to return with C locals, cross-block register liveness, and host MXCSR RTZ+FTZ+DAZ arithmetic (`--regions` build path with AVX2+FMA).
  2. Scan and seed the missing indirect/table function entries in `ovl 209`, `ovl 203`, and hot `w6` job modules (`--extra-funcs`) to drive `[spu-miss]` interpreter fallbacks near zero.
  3. Wire via `--native-hook` with `PS3_SPU_REGIONS=0` instant toggle and automated bit-parity validation against `spu_recomp_rc.c` before enabling.
- **Expected Result:** Cuts `w6` SPU execution/wait by ~40–60% (`12.0 ms -> ~5–7 ms`). *(Note: visible street FPS may still be held near ~40 FPS until Stages 2–3 clear the 27 ms FIFO/Render walls.)*

### Stage 2 — PPU Stack-Frame Promotion (`ppu_frame_locals`) + Interprocedural Call Liveness
- **Root Problem Targeted:** Main PPU thread spends **`15.6 ms/frame`** across ~600 lifted PowerPC functions. Even with `MEMLEAN=ALL` and `regcache`, every non-leaf function still writes and reloads `r14–r31`, `f14–f31`, `lr`, and compiler spills via `vm_write64`/`vm_read64` on guest RAM (`r1 + off`), and writes back full register sets across calls.
- **Concrete Implementation:**
  1. Port **`ppu_frame_locals.py`** dataflow promotion into the `ppu_regcache_v241.py` / `ppu_memacc_v243.py` pipeline across all **27,305** lifted PPU functions: any `r1 + off` frame/spill slot proven private to a function becomes a local C variable instead of hitting guest RAM.
  2. Add whole-program interprocedural register liveness (`callgraph.py` already exists in `ps3recomp/tools/`) so `ctx->gpr` / `ctx->fpr` / `ctx->vr` saves around `func_X(ctx)` skip dead registers.
  3. Validate transformed functions on a differential random-input harness before kicking off the single ~15-minute full 5-TU PPU + ThinLTO rebuild.
- **Expected Result:** Cuts lifted PPU execution overhead by ~20–30% (`15.6 ms -> ~10.5–12.0 ms`), pulling total **Main + SPU** time near or under **`16.67 ms`**.

### Stage 3 — Break the 27 ms FIFO & 20.6 ms D3D12 Render Walls
- **Stage 3A — Parallel FIFO Draw-Prep & 4-Thread D3D12 Command-List Recording:**
  - **Root Problem Targeted:** `d3d12_draw_indexed_one` (`39.4%`) and `vp_record_cb` (`14.9%`) block the FIFO walker for **27.3 ms/frame**, while one render thread spends **13.5 ms** recording 17,000 D3D12 draws sequentially.
  - **Implementation:** Strip the FIFO walker (`gcm_rsx_process_fifo_unlocked`) down to emitting compact draw state packets into per-frame ring chunks, then dispatch a **4-worker thread pool** where each worker runs vertex/index resolution, constant-buffer staging, PSO/SRV binding, and records its own **`ID3D12GraphicsCommandList`** slice (`ExecuteCommandLists(N, lists)` on the GPU queue, strictly respecting render-target pass/barrier boundaries).
- **Stage 3B — VEH Page-Guard (`vm_watch`) Texture Dirty Tracking:**
  - **Root Problem Targeted:** Render thread spends **`7.0 ms/frame`** on `tex` + 3 `tcs_worker` threads hashing ~1,000 textures/frame even when static. *(Our earlier `TEX_WW` `GetWriteWatch` failed because `cellGcmSys` shared FIFO pages and epoch checks forced re-hashing of 97% of textures.)*
  - **Implementation:** Port `vm_watch.c` (`PAGE_READONLY` + Vectored Exception Handler recording per-page dirty epochs) for uploaded texture ranges, paired with mandatory `vm_note_write()` calls inside **every OS file/stream writer** (`sys_fs.c`, `ppu_fs.cpp`, `cellFs.c`, `FIOS_HLE`, `cellSaveData.c`) so kernel reads never fail with `ERROR_NOACCESS`, with a `VM_WATCH_VERIFY=1` parity mode.
- **Expected Result:** FIFO wall drops **`27.3 ms -> ~7–9 ms`**; Render wall drops **`20.6 ms -> ~4–5 ms`**. Combined with Stages 1–2, all 3 walls clear `16.67 ms` together, lifting heavy city streets at `1.5x` draw distance from **32–40 FPS into the 52–60 FPS range**.

### Stage 4 (Stretch Pass if Needed to Lock 60 FPS) — GPU Raw Vertex Fetch & Native `func_00287058`
- **4A — GPU-Native `ByteAddressBuffer` Vertex Fetch (`gow-ascension-pc` model):** Upload raw big-endian PS3 vertex buffers (guarded by `VC_WW`) and generate HLSL vertex-shader fetch/endian-swap permutations so your idle RTX 4060 does `vf_plan` / `vib_build` / format unpacking on the GPU instead of the CPU.
- **4B — Native Multithreaded PPU Submission Hook (`dod3-recomp` `lift_native.py` model):** Promote and parallelize `func_00287058` (`5.8%` of `main`, `w16` render-list submission) with an `INFAMOUS_NATIVE_CHECK=1` runtime parity check.

---

## 4. Scope, Effort, Risk & Approximate Time Estimates

| Stage | Target Wall & Gain | Estimated Code Scope | Effort & Engineering Risk | Approx. Total Time | Build Cycle Speed |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Stage 1: SPU Regions + Ovl Seeds** | SPU `w6` wait: `12 ms -> ~5–7 ms` | ~900–1,300 LOC (`spu_regions.py`, `spu_region.h`, build wiring, tests) | **Medium-High** (Strict float-parity & indirect-branch safety needed) | **~45–75 min** | Fast (~20s SPU + link) |
| **Stage 2: PPU Frame Locals + Liveness** | Main PPU: `15.6 ms -> ~10.5–12 ms` | ~600–900 LOC (`ppu_frame_locals.py`, liveness pass, differential test) | **Medium-High** (Alias safety on `r1+off` pointers & variadic calls) | **~60–90 min** *(includes ~15 min full PPU compile)* | Slow (~15 min 5-TU + ThinLTO) |
| **Stage 3A: Parallel FIFO + 4x D3D12 CmdLists** | FIFO `27.3 ms -> ~7–9 ms`, Render rec `13.5 -> ~4 ms` | ~800–1,200 LOC (`rsx_d3d12_backend.c` worker pool + descriptor sub-heaps) | **High** (D3D12 state/barrier ordering across RT splits must stay exact) | **~60–95 min** | Very Fast (~15s C compile + link) |
| **Stage 3B: VEH `vm_watch` Textures** | Render `tex`: `7.0 ms -> < 1 ms` + frees 3 threads | ~400–600 LOC (`vm_watch.c` + `vm_note_write()` in all FS/FIOS HLE paths) | **Medium-High** (Every OS file read into watched memory must call `vm_note_write`) | **~30–55 min** | Very Fast (~15s) |
| **Stage 4 (Optional Lock-60):** GPU Vtx + `func_00287058` | Removes remaining `vib_build` + PPU submit tax | ~1,000–1,500 LOC (HLSL generator + native C++ PPU hook) | **High** (Shader permutation matrix + native parity) | **~90–120 min** | Fast–Medium |
| **Total (Stages 1–3 Core / 1–4 Full)** | **32–40 FPS -> 52–60 FPS** at `1.5x` 1080p | **~2,700–4,000 LOC** *(~5,500 w/ Stage 4)* | **High (True Port Engineering)** | **~3.5–5.0 hrs** *(~6 hrs w/ Stage 4)* | **3–4 user tests total** |
