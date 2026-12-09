# Phase 0 benchmark route

## Choose the save and route once

Use one manual save in a dense, open part of the city with an available street fight. Use the same slot and reload it at the start of every run. Keep the save intact so the encounter starts from the same state.

Before the first capture, pick a **four-corner loop on wide streets** near the save and a nearby encounter with explosive props or grenades. Record the slot and district, the start corner and facing, the other three corners in order, and the arena entrance. Use these landmarks for every capture, including later tests. Send this route note with the first benchmark ZIP so the route can be repeated.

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

1. From the repo root, run `Bench inFamous.cmd` once. Load the chosen save and take the same short approach to the start corner. Start a three-minute timer when Cole reaches it.
2. **Open streets, about three minutes.** Sprint around the same four corners clockwise at street level. Stay in the open and look down each street as you turn. Continue until the timer ends, then finish the lap. Repeat the same lap count on the second run.
3. **Explosion-heavy fight, about one minute.** Take the same path into the encounter. Use the same opening sequence, such as two grenades into the enemy group followed by detonating the same explosive props. Stay at street level, keep the fight in view, and quit the game normally when the fight is over.
4. Back in the launcher window, press **Enter** for run 2. Wait **15 seconds at the menu** before loading the same save to shift the route by one A/B window. Repeat steps 2–3.
5. Send the ZIP the launcher prints, the route note, and any audible crackle or cutouts. The ZIP contains both stderr logs and `report.md`. Each pair is saved under `infamous-recomp/bench-runs/`.

The two phases alternate every 15 seconds inside each launch. Both run the same baseline settings. For later feature tests, use the same route, change only the feature flags, and set `<NAME>_PHASE=1` so phase 0 is OFF and phase 1 is ON.

## Analyze

The launcher runs the analyzer automatically. To reanalyze a pair from an extracted ZIP, pass the two extracted paths to `python -I tools/bench_analyze.py`.

The analyzer reports each capture and the pooled result. It uses completed windows with at least 30 world frames, pools frame samples before computing p50/p99, and weights RFBOUND means by frames. It uses phase-contained audio windows and compares error rates per observed second. The RFBOUND walk field measures fence wait while the FIFO thread is walking. For the two baseline runs, use the parity spread as a measurement of noise. A baseline can show `FAIL` because the verdict applies the same +1% FPS gate as a feature test.
