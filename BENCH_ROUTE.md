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

## Scripted route

`tools/auto_route.py` drives a fixed, lighter route without a player. Use it for quick A/B checks and diagnostics. Confirm a phase's final result on the manual route above.

```
python -I tools/auto_route.py                 # two runs, same as Bench inFamous.cmd
python -I tools/auto_route.py --diag
python -I tools/auto_route.py --lod 1.25      # one run
python -I tools/auto_route.py --heading 3     # skip the heading scan
```

Before starting, the save must resume on Zeke's rooftop, settings must match the table above, and the game must run fullscreen on the main display. The script takes over the mouse and keyboard. Leave the PC alone until it prints the launcher output. Ctrl+C in its console aborts and releases held keys.

What it does on each run:

1. Waits for the game window, taps Space at the menu (after about 6 s on run 2) and waits until the title shows more than 1,000 draws.
2. Turns around, runs and jumps from the rooftop to the lower roof, then drops to the street.
3. Checks 8 headings and faces the one with the most draws, unless `--heading` fixes it. It prints the chosen heading. Record it with the ZIP.
4. Pans the camera right, left and back with a short strafe for 185 s (`--street-sec`).
5. Aims and throws grenades, shock blasts and bolts at two fixed angles for 25 s (`--explosion-sec`).
6. Closes the game with `WM_CLOSE` and presses Enter at the launcher prompts.

The heading scan and the sleep-timed jumps make the landing spot vary slightly, so draws varied from about 9.4k to 9.7k per frame between sessions. Compare scripted runs only with the scripted-route reference in `PERF_PLAN.md` section 2.

## Analyze

The launcher runs the analyzer automatically. To reanalyze a pair from an extracted ZIP, pass the two extracted paths to `python -I tools/bench_analyze.py`.

The report shows each run and the pooled comparison. It pairs adjacent windows within each run (0 with 1, 2 with 3, and so on), using windows with at least 4.8 seconds of world frames. It reports the mean paired FPS difference and a two-sided 95% Student's t interval. The pooled report warns if the workload drifts outside 36–44 FPS or below 50% of RFBOUND frames classified as FIFO-walk. Use the recorded safe-zone route as the current-area reference. The warning is informational. [NIST confidence-interval method](https://www.itl.nist.gov/div898/handbook/eda/section3/eda352.htm)

Only the pooled verdict decides the result. Per-run verdicts are informational and the +0.5 ms p99 limit applies to the pooled comparison. The pooled FPS interval's lower bound must be above zero, audio must stay within tolerance, and there must be zero CHECK mismatches. The audio gate compares rates in the same adjacent window pairs. An increase of at least three rate-adjusted underrun pads fails on the point estimate. For late holes and give-ups, the gate requires at least three rate-adjusted excess events and a paired 95% interval lower bound above 5 or 2 events per minute, respectively. Blocks/s is reported against a target of 187.5. Same-settings baseline runs measure noise and can miss the feature gain threshold.

## One-run FPS-cap check

From PowerShell in the repo root, run `& '.\Bench inFamous.cmd' --check-fps-cap`. This launches one 40 FPS capture. Resume into gameplay, wait briefly, then quit normally. Confirm the launcher prints `INVALID (FPS cap active)` and send the ZIP it prints. The regular route and second launch are unnecessary for this check.

## Phase 1 diagnostic captures

Use the same reference route for each launch, including the short explosion segment. Leave VSync and the FPS cap off. From PowerShell in the repo root:

```powershell
& '.\Bench inFamous.cmd' --diag
& '.\Bench inFamous.cmd' --lod 1.0
& '.\Bench inFamous.cmd' --lod 1.25
& '.\Bench inFamous.cmd' --lod 1.5
```

The first command collects two runs with the instruments on in phase 1. Press Enter in the launcher between runs and wait six seconds at the menu before resuming run 2. Each LOD command collects one run with the instruments off. Quit the game normally after each route and send the four ZIPs. [Instrumentation and accounting notes](docs/perf/phase1-instrumentation.md)
