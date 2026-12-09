# Phase 0 benchmark route

## Choose the save and route once

Use one manual save in a dense, open part of the city with an available street fight. Use the same slot and reload it at the start of every run. Keep the save intact so the encounter starts from the same state.

Before the first capture, pick a **four-corner loop on wide streets** near the save and a nearby encounter with explosive props or grenades. Record the slot and district, the start corner and facing, the other three corners in order, and the arena entrance. Use these landmarks for every capture, including later tests. Keep this route note with the first pair of logs so the route can be repeated.

## Confirm settings

Check these against `infamous-recomp/settings.ini` in the pause menu under **Settings** before the captures:

| Setting | Value |
|---|---|
| Fullscreen | On |
| VSync / FPS cap | On / 60 |
| Render scale | 1.5 |
| Shadows | On |
| Anisotropic filtering | 16× |
| Mipmaps | On |
| Upscaling / frame generation | Off / Off |
| Language | English |

The remaining saved input settings are keyboard/mouse glyphs on, mouse speed 450, and run by default off. The benchmark launcher sets `LOD_CLASS_SCALE=1.5`. Keep trainer effects and FPS-cap hotkeys off throughout the runs.

## Capture two runs

1. From the repo root, run `Bench inFamous.cmd`. Load the chosen save and take the same short approach to the start corner. Start the route as soon as Cole reaches it.
2. **Open streets, about three minutes.** Sprint around the same four corners clockwise at street level. Stay in the open and look down each street as you turn. Repeat the loop for about three minutes, ending at the start corner. Use the same lap count on both runs and when testing changes later.
3. **Explosion-heavy fight, about one minute.** Take the same path into the chosen encounter. Use the same opening sequence, such as two grenades into the enemy group followed by detonating the same explosive props. Stay at street level and keep the fight in view. Complete the fight and quit the game normally.
4. Rename `infamous-recomp/bench.err.log` to `bench-1.err.log` in the same folder. Relaunch, reload the same save, repeat steps 2–3, then rename the second log to `bench-2.err.log`.
5. Send both stderr logs, the route note, and any audible crackle or cutouts you noticed.

The two phases alternate every 15 seconds inside each launch. Both run the same baseline settings. For later feature tests, use the same route, change only the feature flags, and set `<NAME>_PHASE=1` so phase 0 is OFF and phase 1 is ON.

## Analyze

```powershell
python -I tools/bench_analyze.py infamous-recomp/bench-1.err.log infamous-recomp/bench-2.err.log
```

The analyzer reports each capture and the pooled result. It uses completed windows with at least 30 world frames, pools frame samples before computing p50/p99, and weights RFBOUND means by frames. It uses phase-contained audio windows and compares error rates per observed second. The RFBOUND walk field measures fence wait while the FIFO thread is walking. For the two baseline runs, use the parity spread as a measurement of noise. A baseline can show `FAIL` because the verdict applies the same +1% FPS gate as a feature test.
