# inFAMOUS Reborn Enhanced

A performance and bug-fix fork of [whompay/inFAMOUSreborn](https://github.com/whompay/inFAMOUSreborn), the native
Windows port of **inFamous** (PS3, 2009, European releases `BCES00220` / `BCES00609`). The game's PPU and SPU code is
statically recompiled to x86-64 with [ps3recomp](https://github.com/sp00nznet/ps3recomp) and runs as a normal Windows
program, not under an emulator.

> **Status: work in progress, private.** Upstream development has stopped. This fork continues from upstream commit
> `06a6555` (Merge PR #41) and focuses on three things: game-breaking bugs, audio, and CPU performance in the open
> city. It is **not** supported by the upstream author. Please don't report bugs from this fork upstream.

**This repository contains no game code or data.** You build the game yourself from your own disc dump.

---

## Where things stand

Measured on a Ryzen 7 5800X3D + RTX 4060, 1080p native, `LOD_CLASS_SCALE=1.5` (about 2.25× the console's draw area):

| Scene | Frame rate |
|---|---|
| Heavy open-city traversal | ~36–40 FPS, dips to ~32 |
| Alleys, rooftops, looking at the sky | 55–60 FPS |
| Audio | Clean in normal play (no stutter, no cut-outs) |

The GPU is mostly idle. The limits are CPU threads:
- the RSX FIFO thread, which turns the game's GPU commands into D3D12 draws (~23 ms/frame);
- the D3D12 render thread (~21 ms);
- the main PPU thread, which waits ~12 ms/frame on SPU jobs.

The upstream baseline was never measured on the same setup with the same method, so the table shows current numbers only.

## What this fork changes

All changes are in the git history since `06a6555`. Most are controlled by environment variables in
`installer/infamous.toml` (the launch settings) and `Play inFamous.cmd`.

### Fixes
- **D3D12 cube-map face alignment** (upstream PR #100), plus a guard for `dbt_supported()`. `d83aba0`
- **Black units / ~200 failed texture creates per frame:** D3D12 refuses BC (DXT) textures whose size isn't a
  multiple of 4 (inFamous uses 1×1, 2×2, 256×1 …). These are now decoded to RGBA8 on the CPU. `3006101`
- **30 FPS slow-motion:** the game clamps its time step to 1/30 s. The fork raises the clamp to 1/15 s by writing one
  guest byte. It's on by default; `INFAMOUS_REALTIME_DT=0` restores the original. *Not yet verified for physics side
  effects at low frame rates.* `2761c6d`
- **Double frame pacing** with vsync + the 60 FPS menu cap. `2761c6d`
- **Fast-movement texture flicker:** draw replay (`DRW`) now uses hardware write-watch (`VC_WW`) instead of the software
  dirty tracker, which missed some writes. `2761c6d`, `c1d93dd`

### Audio
- Short audio waits use a Windows high-resolution waitable timer (`AUDIO_PRECISE_WAIT`, `PS3_AUDIO_PRECISE_WAIT`).
  *Note:* an earlier commit in this fork (`d83aba0`) had introduced a busy-wait that cost a full core; `a1fbf6d`
  replaced it. That fixes the fork's own regression; it isn't a gain over upstream.
- The game's audio driver polls the SPU mixer with 1 ms sleeps. `PS3_USLEEP_CAP=0055AFDC:250` shortens that poll to
  0.25 ms, which halves the average wait (1.13 → 0.54 ms). `f3871c5`
- `AUDIO_STRETCH=1` (max 1.25), `AUDIO_STALL_MAX=8`, `PS3_AUDIOCORE_MIN_CPUS=16`, and SPURS spin limits kept at
  `lim=17` so busy SPU workers can't starve audio during explosions. `6c9c95e`, `f3871c5`

### Renderer, SPU, PPU (performance)
- SRV aliasing extended to shadow-receiving draws (the alias key now includes the depth target); unused NULL SRV writes
  skipped; bit-scan loops; cached sampler table; precomputed vertex-program constant runs. `09d691d`, `e6395ed`, `5e1d337`
- SPU runtime hot paths inlined (`spu_img_restore`, cached MFC pointer, coherency bitmap test). `5e1d337`
- Missing SPU job entry points added for overlays 202/211. `8fc1ba6`
- Lean PPU memory accessors applied to all lifted functions (`PORT_PPU_MEMLEAN=ALL`), ThinLTO in the installer build,
  optional `-DPORT_CPU_ARCH=znver3`. `09d691d`
- Logging is quieter unless `PS3_TELEM=1` / `PS3_VERBOSE=1`.

### Quality of life
- **Default Movement** option (Walk or Run by default; hold Shift for the other). `bc40f80`
- `PRESENT_TEARING` (VRR / tearing when vsync is off) is on by default. `PRESENT_TEARING=0` turns it off.
- **Experimental Hor+ ultrawide** (`INFAMOUS_ASPECT=<ratio>`, e.g. `2.388889`). Off by default. It patches 16:9
  constants found in a guest memory range, so treat it as a hack.
- Debug hotkeys (F3/F4/F6/F8/F9) only work with `DEBUG_HOTKEYS=1`. `3006101`
- `BCES00609` accepted by the installer (same executable as `BCES00220`).

### Defaults changed in runtime code (behaviour differs from upstream even without the launcher)
`VC_WW`, `DRW`, `TEX_FAST_DECODE`, `TASKWAIT_ADAPT` and `PRESENT_TEARING` now default **on**. Set any of them to `0`
to get upstream behaviour back.

### Tried and reverted
See [OPTIMIZATION_LOG.md](OPTIMIZATION_LOG.md) §4:
- `SPURS_INST1_NAP=1` (choppy audio);
- `VC_SWD` (flicker);
- `ANIM_LOD` / `ADAPT_LOD` (half-rate animation, short draw distance);
- reserving extra cores;
- `lim=12` (audio starvation);
- `TEX_WW` (texture skip that almost never skipped);
- audio "ahead-resync" (crackling).

## Where it's heading

The plan is in **[PERF_PLAN.md](PERF_PLAN.md)**. In short:
1. **Benchmark first:** a fixed route, A/B testing within one run, a log analyzer that reports PASS/FAIL, and a measured
   noise floor.
2. **Diagnostics before rewrites:** is the 12 ms SPU wait slow SPU code or slow scheduling? Why did texture write-watch
   fail? Where does the FIFO thread spend its time? How does frame time change with draw distance?
3. **FIFO thread:** parallel per-draw preparation (target < 12 ms).
4. **Render thread:** texture change tracking, then parallel D3D12 command-list recording (target < 14 ms).
5. **Main thread + SPU:** scheduling fixes or a whole-function SPU compiler for the hot culling jobs, depending on step 2.

Rules for every change: opt-in and A/B-able, a CHECK mode that compares against the old code, numbers in the commit
message, and reverts logged as reverts. Target: a measured 50+ FPS in heavy city scenes with clean audio; 60 FPS at
1.5× draw distance is a stretch goal.

| Document | Contents |
|---|---|
| [PERF_PLAN.md](PERF_PLAN.md) | The active plan: phases, rules, acceptance criteria |
| [OPTIMIZATION_LOG.md](OPTIMIZATION_LOG.md) | Every change, revert and measurement so far |
| [OVERHAUL_ROADMAP.md](OVERHAUL_ROADMAP.md) | Earlier draft roadmap and a comparison with other PS3 recomps (background; its time estimates are not realistic) |

---

## Building and playing

There are no prebuilt releases for this fork yet. Build from source:

**Requirements:**
- Windows 10/11 x64 and a D3D12 GPU.
- [Python 3.10+](https://www.python.org/downloads/) on PATH.
- [Visual Studio 2022 Build Tools](https://visualstudio.microsoft.com/downloads/) with **Desktop development with C++**
  and **C++ Clang Compiler for Windows**.
- [Rust](https://rustup.rs) (for the installer).
- Your own European disc dump. [RPCS3](https://rpcs3.net) is needed only if you have `EBOOT.BIN` but no decrypted
  `EBOOT.elf`.
- About 10 GB of disk space and 16 GB of RAM.

```bat
cd installer
cargo build --release
target\release\infamous-installer --game "D:\Dumps\inFamous"
```

`infamous-installer doctor` checks the requirements. Finished steps are skipped on re-runs. See
[installer/README.md](installer/README.md) for details.

Run the game with **inFamous** (launcher with options) or `Play inFamous.cmd`. Settings are also in the pause menu
(**Settings**) and saved to `settings.ini`. **F10** opens the trainer (`TRAINER=0` disables it).

Self-update (`Update inFamous.cmd`) is configured in `installer/infamous.toml` `[update].repo`. It doesn't work while
this repository is private.

### DLSS / FSR (optional)
Download the source ZIP of [NVIDIA/DLSS](https://github.com/NVIDIA/DLSS) and/or
[FidelityFX-SDK](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK). Extract them next to `infamous-recomp` as
`dlss-sdk\` (containing `include\` and `lib\`) and `fsr-sdk\` (containing `Kits\`). Then rebuild once:

```bat
type nul > .installer\update.pending
"Update inFamous.cmd"
```

Enable them in game under **Settings > Upscaling / Frame Generation**. They take effect after a restart.

## Repository layout

| Path | Contents |
|---|---|
| `ps3recomp/` | Recompiler toolkit and runtime: PPU/SPU lifters, HLE libraries, RSX on D3D12, audio, input |
| `infamous-recomp/` | Game-specific code: entry point, stubs and fixes, clock probe, trainer |
| `installer/` | Setup / CLI installer, `infamous.toml` (pipeline and launch settings), patches applied to generated code |

## Credits

- [whompay/inFAMOUSreborn](https://github.com/whompay/inFAMOUSreborn): the original port this fork is built on.
- [ps3recomp](https://github.com/sp00nznet/ps3recomp) by sp00nznet and contributors (MIT, see
  [ps3recomp/CONTRIBUTORS.md](ps3recomp/CONTRIBUTORS.md)).
- Upstream community PRs: #41 (EddyGameDev), #82 (artcrur), #89 (MobileHomeGundam), #100.
- [RPCS3](https://rpcs3.net), for executable decryption.
- Sucker Punch Productions, for the game.
