# Phase 0 benchmark route

## Use the safe zone as the starting point

Resume from the same checkpoint or game progress on both launches so the game puts Cole in the same safe zone. Pick one exit and a short street loop nearby. Use a recognizable landmark just outside the exit as the starting line, such as a gate or the first crosswalk. Pick one street for the explosion segment after the loop.

Keep the exit, turns, and explosion location consistent. Traffic, pedestrians, and enemies may vary. Take a small dodge if needed and carry on. Mention major detours, deaths, or a different spawn when you send the ZIP.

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

1. Run `Bench inFamous.cmd` once. Resume normally, leave the safe zone by the chosen exit, and start a three-minute timer when Cole reaches the landmark.
2. **Open streets, about three minutes.** Follow the same street-level loop in the same direction. Continue until the timer ends, then finish that lap. Repeat the same lap count on run 2.
3. **Explosions, about one minute.** At the chosen street, use the same sequence of explosive attacks aimed at the same landmarks. Fight the enemies that show up. If the street is empty, repeat the attacks at the same spots anyway. Quit the game normally afterward.
4. Back in the launcher window, press **Enter** for run 2. Wait **15 seconds at the main menu**, then resume from the same checkpoint and repeat the route from the safe-zone exit.
5. Send the ZIP the launcher prints, the route note, and any audible crackle or cutouts. The ZIP contains both stderr logs and `report.md`. Each pair is saved under `infamous-recomp/bench-runs/`.

The two phases alternate every 15 seconds inside each launch. Both run the same baseline settings. For later feature tests, use the same route, change only the feature flags, and set `<NAME>_PHASE=1` so phase 0 is OFF and phase 1 is ON.

## Analyze

The launcher runs the analyzer automatically. To reanalyze a pair from an extracted ZIP, pass the two extracted paths to `python -I tools/bench_analyze.py`.

The analyzer reports each capture and the pooled result. It uses completed windows with at least 30 world frames, pools frame samples before computing p50/p99, and weights RFBOUND means by frames. It uses phase-contained audio windows and compares error rates per observed second. The RFBOUND walk field measures fence wait while the FIFO thread is walking. For the two baseline runs, use the parity spread as a measurement of noise. A baseline can show `FAIL` because the verdict applies the same +1% FPS gate as a feature test.
