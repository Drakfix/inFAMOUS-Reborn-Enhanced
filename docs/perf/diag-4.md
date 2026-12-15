# Diagnostic D4: Draw-Distance Cost Curve (`LOD_CLASS_SCALE`)

**Captures (all single-run, instruments OFF, identical scripted (`tools/auto_route.py`) rooftop-to-street sweep + 25 s explosions):**
- `LOD_CLASS_SCALE=1.0`: `infamous-recomp/bench-runs/20261215-161215-zpafdcx_.zip` (305 s)
- `LOD_CLASS_SCALE=1.25`: `infamous-recomp/bench-runs/20261215-161726-icbyyawv.zip` (307 s)
- `LOD_CLASS_SCALE=1.5`: `infamous-recomp/bench-runs/20261215-162239-md2wy8td.zip` (306 s)

**Analyzer:** `python -I tools/bench_analyze.py <bench-1.err.log>` (19 adjacent 0/1 pairs per run; all three passed audio health within tolerance with 0 underrun pads and 0 CHECK mismatches).

---

## 1. Summary Table (Pooled Means Across Phase 0 and Phase 1)

| Metric | `LOD 1.0` | `LOD 1.25` | `LOD 1.5` | Delta (`1.0 -> 1.5`) |
|---|---:|---:|---:|---:|
| **Draws / world frame** | **8,459** (8,368 / 8,550) | **8,694** (8,628 / 8,760) | **9,381** (9,388 / 9,374) | **+922 (+10.9%)** |
| **Mean FPS** | **59.55** (59.85 / 59.26) | **58.62** (58.50 / 58.73) | **53.56** (53.41 / 53.72) | **-5.99 FPS (-10.1%)** |
| **RFBOUND Frame (ms)** | **16.79** (16.71 / 16.87) | **17.06** (17.09 / 17.03) | **18.67** (18.72 / 18.61) | **+1.88 ms** |
| Frame p50 / p99 (ms) | 16.64 / 23.75 | 16.83 / 24.25 | 17.83 / 29.89 | +1.19 / +6.14 ms |
| **RFBOUND3 FIFO walk (ms/frame)** | **14.39** (14.31 / 14.46) | **14.95** (14.99 / 14.90) | **17.34** (17.40 / 17.27) | **+2.95 ms (+20.5%)** |
| **RFBOUND Render exec (ms)** | **6.67** (6.64 / 6.69) | **7.17** (7.18 / 7.16) | **8.94** (9.00 / 8.88) | **+2.27 ms (+34.0%)** |
| **RFBOUND Task-wait all (ms)** | **7.44** (7.38 / 7.49) | **7.54** (7.51 / 7.56) | **7.49** (7.47 / 7.50) | **+0.05 ms (+0.7%)** |
| **RFBOUND Fence wait (ms)** | **0.28** (0.32 / 0.23) | **0.46** (0.52 / 0.40) | **1.54** (1.63 / 1.44) | **+1.26 ms** |
| **Main path est. (Frame - Fence)** | **16.51 ms** | **16.60 ms** | **17.13 ms** | **+0.62 ms** |
| **FIFO-walk class share** | **16.1%** | **24.9%** | **52.5%** | **+36.4 pp** |
| **Main-bound class share** | **83.9%** | **75.1%** | **47.5%** | **-36.4 pp** |
| Audio health / underrun pads | OK / 0 | OK / 0 | OK / 0 | Clean |

---

## 2. Cost per 1,000 Draws (`LOD 1.0 -> 1.5`, +922 Draws/Frame)

| Stage | Delta (`1.0 -> 1.5`) | Slope (ms per 1,000 draws) |
|---|---:|---:|
| **FIFO walk (`RFBOUND3`)** | +2.95 ms | **~3.20 ms / 1k draws** |
| **Render thread exec (`rf exec`)** | +2.27 ms | **~2.46 ms / 1k draws** |
| **Main-thread task-wait (`tw(all)`)** | +0.05 ms | **~0.05 ms / 1k draws** (flat) |
| **Main path (`Frame - Fence`)** | +0.62 ms | **~0.67 ms / 1k draws** |

> [!NOTE]
> The ~3.20 ms per 1,000 draws FIFO slope does not extrapolate linearly to heavy streets: applied linearly it would predict over 30 ms at 13k draws, whereas the manual reference measured 23.9 ms. Draw count alone does not set the FIFO cost.

---

## 3. Interpretation

1. **Separate-session variance vs. the `1.25 -> 1.5` crossover:**
   - Because each `LOD_CLASS_SCALE` capture is a separate session (and single-run scripted A/A noise is ±1.9 FPS), the `0.93 FPS` difference between `LOD 1.0` (`59.55 FPS`, 14.39 ms FIFO) and `LOD 1.25` (`58.62 FPS`, 14.95 ms FIFO) is within session-to-session noise. Both are 75–84% main-bound with negligible fence wait (`0.28–0.46 ms`).
   - Only the **`1.25 -> 1.5` step is clearly above noise**: adding ~687 draws/frame pushes FIFO walk (+2.39 ms to 17.34 ms) past the main path (17.13 ms), triggering fence waits (`0.46 -> 1.54 ms`), flipping the frame class to **52.5% FIFO-walk**, raising p99 by +5.6 ms (`24.25 -> 29.89 ms`), and costing **-5.06 FPS** (`58.62 -> 53.56 FPS`).
2. **Which optimization helps at each workload:**
   - **At `LOD 1.0–1.25` (or moderate streets):** The game is already main-bound (75–84%). Phase 4 (SPU `w6` compute / `w2` scheduling) directly raises FPS here; `LOD_CLASS_SCALE=1.25` is also a strong fallback that already averages **58.6 FPS** on the scripted route.
   - **At `LOD 1.5` (and heavy 13k–18k draw streets):** FIFO walk scales at **~3.20 ms per 1,000 draws** and render exec at **~2.46 ms per 1,000 draws**, so heavy streets quickly become FIFO-bound (and then render-bound if `rf exec` climbs past 16–20 ms). Keeping `LOD_CLASS_SCALE=1.5` at 50–60 FPS requires **Phase 2 (parallel draw prep)** first to break the FIFO wall, followed by **Phase 3A (fix texture write-watch)** and **Phase 4** to pull the render and main paths down together.
