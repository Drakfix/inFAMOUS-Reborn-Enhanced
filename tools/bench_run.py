"""Capture and package two inFamous benchmark runs from the same launcher."""

import argparse
import os
from datetime import datetime
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp
from time import monotonic, sleep
from zipfile import ZIP_DEFLATED, ZipFile

ANALYZER = Path(__file__).with_name("bench_analyze.py")
ASYNC_START = b"[LOG_ASYNC] v241C ON:"
ASYNC_DONE = b"[LOG_ASYNC] v241C drain helper done:"


def wait_for_log(log):
    with log.open("rb") as stream:
        if ASYNC_START not in stream.read(4096):
            return
        deadline = monotonic() + 10
        while monotonic() < deadline:
            stream.seek(max(0, log.stat().st_size - 4096))
            if any(line.startswith(ASYNC_DONE) for line in stream.read().splitlines(keepends=True)
                   if line.endswith(b"\n")):
                return
            sleep(0.1)
    raise RuntimeError(f"Timed out waiting for the game to finish writing {log.name}")


def capture(game, disc, folder, run, *, cap_check=False, lod=None, diagnostics=False):
    stderr = folder / f"bench-{run}.err.log"
    stdout = folder / f"bench-{run}.out.log"
    env = None
    if diagnostics:
        env = dict(os.environ, TWDECOMP="1", FIFOPROF="1", TEXCHURN="1", DIAG_PHASE="1")
    if lod:
        env = dict(os.environ, LOD_CLASS_SCALE=lod, TWDECOMP="0", FIFOPROF="0", TEXCHURN="0")
    if cap_check:
        env = dict(os.environ, UI_FPS_CAP="40", INFAMOUS_FPS_CAP="40")
        print("FPS cap check at 40 FPS. Load into gameplay, wait briefly, then quit normally.", flush=True)
    elif lod:
        print(f"LOD_CLASS_SCALE={lod}. Follow the full reference route once and quit normally.", flush=True)
    else:
        print(f"Run {run}/2: start from the safe-zone exit, run the three-minute loop, then do the explosion segment.",
              flush=True)
    started = monotonic()
    with stdout.open("wb") as out, stderr.open("wb") as err:
        if diagnostics:
            err.write(b"[DIAG] TWDECOMP=1 FIFOPROF=1 TEXCHURN=1 DIAG_PHASE=1\n")
            err.flush()
        result = subprocess.run([game, disc], stdout=out, stderr=err, env=env, check=False)
    elapsed = monotonic() - started
    wait_for_log(stderr)
    with stderr.open(encoding="utf-8", errors="replace") as log:
        for line in log:
            if line.startswith("[BENCH] INVALID WARNING:"):
                print(line.rstrip(), file=sys.stderr)
    if result.returncode:
        raise RuntimeError(f"Run {run} exited with code {result.returncode}. See {stderr.name}")
    notes = f"Run {run} lasted {elapsed:.0f} s from launch to exit."
    if not cap_check and elapsed < 180:
        notes += " This is shorter than the street segment alone."
    print(notes, flush=True)
    return stderr, notes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path)
    parser.add_argument("disc", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check-fps-cap", action="store_true", help="Run a single deliberately capped capture")
    modes.add_argument("--diag", action="store_true", help="Capture two runs with diagnostics gated to phase 1")
    modes.add_argument("--lod", choices=("1.0", "1.25", "1.5"), help="Capture one run at a fixed draw-distance scale")
    args = parser.parse_args()

    output = Path.cwd() / "bench-runs"
    output.mkdir(exist_ok=True)
    prefix = datetime.now().strftime("%Y%m%d-%H%M%S-")
    folder = Path(mkdtemp(prefix=prefix, dir=output))
    print(f"Benchmark captures will be saved in {folder}", flush=True)
    try:
        game, disc = args.game.resolve(), args.disc.resolve()
        first, first_note = capture(game, disc, folder, 1, cap_check=args.check_fps_cap,
                                    lod=args.lod, diagnostics=args.diag)
        logs, notes = [first], [first_note]
        if not args.check_fps_cap and not args.lod:
            input("Press Enter for run 2. Wait 6 seconds at the menu, then resume from the same checkpoint. ")
            second, second_note = capture(game, disc, folder, 2, diagnostics=args.diag)
            logs.append(second)
            notes.append(second_note)

        report = folder / "report.md"
        result = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", str(ANALYZER), *map(str, logs)],
            stdout=subprocess.PIPE, encoding="utf-8", check=False,
        )
        if result.returncode not in (0, 1):
            raise RuntimeError(f"Analyzer exited with code {result.returncode}")
        title = "inFamous FPS cap check" if args.check_fps_cap else "inFamous benchmark"
        if args.lod:
            title = f"inFamous benchmark (LOD_CLASS_SCALE={args.lod})"
        if args.diag:
            title = "inFamous benchmark (diagnostics on phase 1)"
        report.write_text(
            f"# {title}\n\n" + "".join(f"- {note}\n" for note in notes) + f"\n{result.stdout}",
            encoding="utf-8",
        )

        bundle = folder.with_suffix(".zip")
        with ZipFile(bundle, "x", compression=ZIP_DEFLATED) as archive:
            for path in (report, *logs):
                archive.write(path, arcname=path.name)
    except (OSError, RuntimeError, EOFError, KeyboardInterrupt) as error:
        print(f"Benchmark stopped. Captured files are in {folder}. {error}", file=sys.stderr)
        return 1

    print(f"Share this ZIP: {bundle}")
    if args.check_fps_cap:
        expected = ("**Verdict: INVALID**", "FPS cap active at startup", "FPS cap active in game")
        if not all(message in result.stdout for message in expected):
            print("FPS cap check did not confirm all expected cap markers. See report.md.", file=sys.stderr)
            return 1
        print("FPS cap check confirmed: INVALID (FPS cap active).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
