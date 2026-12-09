# Phase 0 benchmark route

## Use the safe zone as the starting point

Resume from the same checkpoint or game progress on both launches so the game puts Cole in the same safe zone. Take a fixed approach from one exit to the **dense open-street area where traversal drops to 32–40 FPS**. Use F1 to see FPS if needed. Pick a loop that stays on the broad, busy streets, with a fixed start landmark in the dense area. Pick a nearby street for the short explosion segment.

Keep the exit, turns, and explosion location consistent. Traffic, pedestrians, and enemies may vary. Take a small dodge if needed and carry on. Mention major detours, deaths, or a different spawn when you send the ZIP.

## Confirm settings

Check these against `infamous-recomp/settings.ini` in the pause menu under **Settings** before the captures:

| Setting | Value |
|---|---|
| Fullscreen | On |
| VSync / Frame Rate Limit | Off / Off for the benchmark |
| Render scale | 1.5 |
| Shadows | On |
| Anisotropic filtering | 16× |
| Mipmaps | On |
| Upscaling / frame generation | Off / Off |
| Language | English |

The launcher uses its own VSync and FPS cap settings at startup. Leave both Off during each capture. The analyzer marks a capture invalid if VSync or a frame limit is active.

The remaining saved input settings are keyboard/mouse glyphs on, mouse speed 450, and run by default off. The benchmark launcher sets `LOD_CLASS_SCALE=1.5`. Keep trainer effects and FPS-cap hotkeys off throughout the runs.

## Capture two runs

1. Run `Bench inFamous.cmd` once. Resume normally, leave by the same safe-zone exit, and start a three-minute timer at the dense-street landmark.
2. **Dense open streets, about three minutes.** Follow the same route at street level with the camera facing down the busy streets. Stay out of alleys, rooftops, and the safe zone. Continue until the timer ends, then finish that lap. Repeat the same lap count on run 2.
3. **Explosions, 20–30 seconds.** At the chosen street, use the same sequence of explosive attacks aimed at the same landmarks. Fight the enemies that show up. If the street is empty, repeat the attacks at the same spots anyway. Quit the game normally afterward.
4. Back in the launcher window, press **Enter** for run 2. Wait **6 seconds at the main menu**, then resume from the same checkpoint and repeat the route from the safe-zone exit.
5. Send the ZIP the launcher prints, the route note, and any audible crackle or cutouts. The ZIP contains both stderr logs and `report.md`. Each pair is saved under `infamous-recomp/bench-runs/`.

The two phases alternate every six seconds inside each launch. Both run the same baseline settings. For later feature tests, use the same route, change only the feature flags, and set `<NAME>_PHASE=1` so phase 0 is OFF and phase 1 is ON.

## Analyze

The launcher runs the analyzer automatically. To reanalyze a pair from an extracted ZIP, pass the two extracted paths to `python -I tools/bench_analyze.py`.

The report shows each run and the pooled comparison. It pairs adjacent windows within each run (0 with 1, 2 with 3, and so on), using windows with at least 4.8 seconds of world frames. It reports the mean paired FPS difference and a two-sided 95% Student's t interval. The dense-route target is more than half of RFBOUND frames classified as FIFO-walk and mean render-thread execution above 18 ms. The report flags misses. Use the recorded safe-zone route as the reference for the current area, where render execution averaged 16.55 ms. The 18 ms target remains a comparison point for heavier areas. [NIST confidence-interval method](https://www.itl.nist.gov/div898/handbook/eda/section3/eda352.htm)

A feature passes when the FPS interval's lower bound is above zero, p99 rises by at most 0.5 ms, audio stays within tolerance, and there are zero CHECK mismatches. The audio gate compares rates in the same adjacent window pairs. It flags a regression when there are at least three excess events and the paired 95% interval's lower bound exceeds 2 underrun pads, 5 late holes, or 2 give-ups per observed minute. Blocks/s is reported against a target of 187.5. Same-settings baseline runs measure noise and can miss the feature gain threshold.
