"""Report paired benchmark telemetry from one or more inFamous stderr captures."""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import math
from pathlib import Path
import re

TARGET_RATE = 187.5
NUMBER = r"\d+(?:\.\d+)?"
ABFPS = re.compile(
    rf"\[ABFPS\] phase (\d+) x 0x[\da-fA-F]+: (\d+) world frames, "
    rf"{NUMBER} fps, mean ({NUMBER}) ms"
    r", (\d+) frames > 50 ms"
)
ABFRAME = re.compile(rf"\[ABFRAME\] phase (\d+):((?: {NUMBER})+)")
RFBOUND = re.compile(
    rf"\[RFBOUND\] \S+ (\d+) world frames: main-bound (\d+) \| rsx-direct (\d+) "
    rf"\| fifo-walk (\d+) \| rf-saturated (\d+) \| means ms: frame ({NUMBER}) "
    rf"fence ({NUMBER}) \(walk ({NUMBER}) [^)]*\).*?\| rf exec ({NUMBER}) "
    rf".*?\| tw\(all\) ({NUMBER}) \| abx 0x[\da-fA-F]+ phase (\d+)"
)
AUDIO = re.compile(
    rf"\[audio-rate\] ({NUMBER}) blocks/s .*?device underrun pads (\d+), "
    rf".*?late holes played (\d+) .*?give-ups (\d+),.*? phase (-?\d+) window_ms ({NUMBER})"
)
CHECK = re.compile(r"\[([\w-]+-CHECK)\](?:[ \t]+(mismatch)\b)?", re.IGNORECASE)
RF_TIMES = ("Frame", "Fence", "Fence while FIFO walks", "Render thread exec", "Task-wait (all)")
RF_CLASSES = ("Main-bound", "RSX-direct", "FIFO-walk", "Render saturated")
AUDIO_ERRORS = ("Underrun pads", "Late holes", "Give-ups")


@dataclass
class Phase:
    samples: list = field(default_factory=list)
    frames: int = 0
    slow: int = 0
    rf_frames: int = 0
    rf_times: Counter = field(default_factory=Counter)
    rf_classes: Counter = field(default_factory=Counter)
    audio_ms: float = 0
    audio_rate_ms: float = 0
    audio_errors: Counter = field(default_factory=Counter)

    def merge(self, other):
        self.samples.extend(other.samples)
        self.frames += other.frames
        self.slow += other.slow
        self.rf_frames += other.rf_frames
        self.rf_times.update(other.rf_times)
        self.rf_classes.update(other.rf_classes)
        self.audio_ms += other.audio_ms
        self.audio_rate_ms += other.audio_rate_ms
        self.audio_errors.update(other.audio_errors)


@dataclass
class Capture:
    phases: tuple = field(default_factory=lambda: (Phase(), Phase()))
    checks: Counter = field(default_factory=Counter)
    issues: list = field(default_factory=list)


def read_capture(lines):
    capture = Capture()
    samples = defaultdict(list)
    summaries = {}
    rf = defaultdict(Phase)
    audio = defaultdict(Phase)
    for line in lines:
        if match := ABFRAME.search(line):
            phase, values = match.groups()
            samples[int(phase)].extend(map(float, values.split()))
        if match := ABFPS.search(line):
            phase, frames, mean_ms, slow = match.groups()
            phase = int(phase)
            if phase in summaries:
                capture.issues.append(f"Duplicate ABFPS summary for phase {phase}")
            summaries[phase] = (int(frames), float(mean_ms), int(slow))
        if match := RFBOUND.search(line):
            frames, *values, phase = match.groups()
            frames = int(frames)
            stats = rf[int(phase)]
            stats.rf_frames += frames
            stats.rf_classes.update(dict(zip(RF_CLASSES, map(int, values[:4]))))
            stats.rf_times.update(
                {name: float(value) * frames for name, value in zip(RF_TIMES, values[4:])}
            )
        if match := AUDIO.search(line):
            rate, pads, holes, giveups, phase, window = match.groups()
            if int(phase) >= 0:
                stats = audio[int(phase)]
                stats.audio_ms += float(window)
                stats.audio_rate_ms += float(rate) * float(window)
                stats.audio_errors.update(dict(zip(AUDIO_ERRORS, map(int, (pads, holes, giveups)))))
        for tag, mismatch in CHECK.findall(line):
            capture.checks[tag.upper()] += bool(mismatch)

    # Only phases with an ABFPS summary finished with enough world frames.
    for phase, (frames, mean_ms, slow) in summaries.items():
        values = samples[phase]
        if len(values) != frames or not sum(values):
            capture.issues.append(f"Phase {phase} has {len(values)} frame samples for {frames} frames")
            continue
        if abs(sum(values) / frames - mean_ms) > 0.005001 or slow > frames:
            capture.issues.append(f"Phase {phase} has inconsistent ABFPS totals")
            continue
        stats = capture.phases[phase & 1]
        stats.frames += frames
        stats.samples.extend(values)
        stats.slow += slow
        stats.merge(rf[phase])
        stats.merge(audio[phase])
    for parity, stats in enumerate(capture.phases):
        if not (stats.frames and stats.rf_frames and stats.audio_ms):
            capture.issues.append(f"Parity {parity} is missing ABFPS samples, RFBOUND, or phase-tagged audio")
    return capture


def metrics(phase):
    samples = sorted(phase.samples)
    return {
        "World frames": phase.frames,
        "Mean FPS": phase.frames * 1000 / sum(samples) if samples else None,
        "Frame p50 (ms)": samples[math.ceil(len(samples) * 0.50) - 1] if samples else None,
        "Frame p99 (ms)": samples[math.ceil(len(samples) * 0.99) - 1] if samples else None,
        "Frames > 50 ms": phase.slow if samples else None,
        "RFBOUND frames": phase.rf_frames,
        **{
            f"RFBOUND {name} (ms)": phase.rf_times[name] / phase.rf_frames if phase.rf_frames else None
            for name in RF_TIMES
        },
        **{name: phase.rf_classes[name] if phase.rf_frames else None for name in RF_CLASSES},
        "Audio observed (s)": phase.audio_ms / 1000,
        "Audio blocks/s (target 187.5)": (
            phase.audio_rate_ms / phase.audio_ms if phase.audio_ms else None
        ),
        **{name: phase.audio_errors[name] if phase.audio_ms else None for name in AUDIO_ERRORS},
    }


def audio_regressed(off, on):
    rate = "Audio blocks/s (target 187.5)"
    rate_worse = abs(on[rate] - TARGET_RATE) > abs(off[rate] - TARGET_RATE) + 1e-9
    errors_worse = any(
        on[name] / on["Audio observed (s)"] > off[name] / off["Audio observed (s)"]
        for name in AUDIO_ERRORS
    )
    return rate_worse or errors_worse


def verdict(capture, off, on):
    if capture.issues:
        return ["Incomplete or inconsistent telemetry"]
    reasons = []
    if on["Mean FPS"] + 1e-9 < off["Mean FPS"] * 1.01:
        reasons.append("FPS gain below 1%")
    if on["Frame p99 (ms)"] - off["Frame p99 (ms)"] > 0.5 + 1e-9:
        reasons.append("p99 rose by more than 0.5 ms")
    if audio_regressed(off, on):
        reasons.append("Audio regressed")
    if sum(capture.checks.values()):
        reasons.append("CHECK mismatches")
    return reasons


def format_value(value, signed=False):
    if value is None:
        return "N/A"
    sign = "+" if signed else ""
    return format(value, sign + ("d" if isinstance(value, int) else ".2f"))


def render(capture):
    off, on = map(metrics, capture.phases)
    table = ["| Metric | Phase 0 | Phase 1 | Delta (1 - 0) |", "|---|---:|---:|---:|"]
    for name, left in off.items():
        right = on[name]
        delta = None if left is None or right is None else right - left
        table.append(
            f"| {name} | {format_value(left)} | {format_value(right)} | {format_value(delta, True)} |"
        )
    if off["Mean FPS"] and on["Mean FPS"]:
        table.append(f"\nFPS change {100 * (on['Mean FPS'] / off['Mean FPS'] - 1):+.2f}%.")
    checks = ", ".join(f"{tag} {count}" for tag, count in sorted(capture.checks.items()))
    table.append(f"\nCHECK mismatches: {sum(capture.checks.values())}" + (f" ({checks})" if checks else ""))
    reasons = verdict(capture, off, on)
    audio = "insufficient telemetry"
    if off["Audio observed (s)"] and on["Audio observed (s)"]:
        audio = "regressed" if audio_regressed(off, on) else "no regression"
    table.append(f"Audio health: {audio}.")
    table.extend(f"- {issue}" for issue in capture.issues)
    table.append(f"\n**Verdict: {'FAIL' if reasons else 'PASS'}**" + (f" ({', '.join(reasons)})" if reasons else ""))
    return "\n".join(table), not reasons


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", metavar="bench.err.log", type=Path, nargs="+")
    args = parser.parse_args()
    pooled = Capture()
    passed = True
    for path in args.logs:
        try:
            with path.open(encoding="utf-8-sig", errors="replace") as log:
                capture = read_capture(log)
        except OSError as error:
            parser.error(str(error))
        report, run_passed = render(capture)
        print(f"### {path.name}\n\n{report}\n")
        passed &= run_passed
        for total, phase in zip(pooled.phases, capture.phases):
            total.merge(phase)
        pooled.checks.update(capture.checks)
        pooled.issues.extend(f"{path.name}: {issue}" for issue in capture.issues)
    if len(args.logs) > 1:
        report, pooled_passed = render(pooled)
        print(f"### Pooled\n\n{report}")
        passed &= pooled_passed
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
