"""Capture and package two inFamous benchmark runs from the same launcher."""

import argparse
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


def capture(game, disc, folder, run):
    stderr = folder / f"bench-{run}.err.log"
    stdout = folder / f"bench-{run}.out.log"
    print(f"Run {run}/2: start from the safe-zone exit, run the three-minute loop, then do the explosion segment.",
          flush=True)
    started = monotonic()
    with stdout.open("wb") as out, stderr.open("wb") as err:
        result = subprocess.run([game, disc], stdout=out, stderr=err, check=False)
    elapsed = monotonic() - started
    wait_for_log(stderr)
    with stderr.open(encoding="utf-8", errors="replace") as log:
        for line in log:
            if line.startswith("[BENCH] INVALID WARNING:"):
                print(line.rstrip(), file=sys.stderr)
    if result.returncode:
        raise RuntimeError(f"Run {run} exited with code {result.returncode}. See {stderr.name}")
    notes = f"Run {run} lasted {elapsed:.0f} s from launch to exit."
    if elapsed < 180:
        notes += " This is shorter than the street segment alone."
    print(notes, flush=True)
    return stderr, notes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path)
    parser.add_argument("disc", type=Path)
    args = parser.parse_args()

    output = Path.cwd() / "bench-runs"
    output.mkdir(exist_ok=True)
    prefix = datetime.now().strftime("%Y%m%d-%H%M%S-")
    folder = Path(mkdtemp(prefix=prefix, dir=output))
    print(f"Benchmark captures will be saved in {folder}", flush=True)
    try:
        first, first_note = capture(args.game.resolve(), args.disc.resolve(), folder, 1)
        input("Press Enter for run 2. Wait 6 seconds at the menu, then resume from the same checkpoint. ")
        second, second_note = capture(args.game.resolve(), args.disc.resolve(), folder, 2)

        report = folder / "report.md"
        result = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", str(ANALYZER), str(first), str(second)],
            stdout=subprocess.PIPE, encoding="utf-8", check=False,
        )
        if result.returncode not in (0, 1):
            raise RuntimeError(f"Analyzer exited with code {result.returncode}")
        report.write_text(
            f"# inFamous benchmark\n\n- {first_note}\n- {second_note}\n\n{result.stdout}",
            encoding="utf-8",
        )

        bundle = folder.with_suffix(".zip")
        with ZipFile(bundle, "x", compression=ZIP_DEFLATED) as archive:
            for path in (report, first, second):
                archive.write(path, arcname=path.name)
    except (OSError, RuntimeError, EOFError, KeyboardInterrupt) as error:
        print(f"Benchmark stopped. Captured files are in {folder}. {error}", file=sys.stderr)
        return 1

    print(f"Share this ZIP: {bundle}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
