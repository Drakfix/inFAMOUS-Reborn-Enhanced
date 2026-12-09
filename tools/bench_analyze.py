"""Report paired benchmark telemetry from one or more inFamous stderr captures."""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import math
from pathlib import Path
import re
from statistics import mean, stdev

WINDOW_SECONDS = 6
MIN_WORLD_MS = 0.8 * WINDOW_SECONDS * 1000
# Two-sided 95% Student t critical values (NIST/SEMATECH). Use the closest
# tabulated lower df for a conservative interval between entries.
T_CRITICAL_95 = (
    12.706205, 4.302653, 3.182447, 2.776446, 2.570582, 2.446912, 2.364624, 2.306004,
    2.262157, 2.228139, 2.200985, 2.178813, 2.160369, 2.144787, 2.131450, 2.119906,
    2.109816, 2.100923, 2.093025, 2.085963, 2.079614, 2.073873, 2.068658, 2.063899,
    2.059539, 2.055529, 2.051831, 2.048407, 2.045230, 2.042273,
)
NUMBER = r"\d+(?:\.\d+)?"
STARTUP = re.compile(
    r"^\[BENCH\] startup vsync=(\d+) fps_cap=(-?\d+) legacy_cap=(\d+) window_sec=(\d+)$"
)
VSYNC = re.compile(r"^\[D3D12\] present sync interval [1-9]\d*\b", re.IGNORECASE)
FPS_CAP = re.compile(
    r"^\[FPSCAP\].*(?:cap ON\b|\b[1-9]\d* fps cap\s*$|frame cap [1-9]\d*|\(cap [1-9]\d*)",
    re.IGNORECASE,
)
INVALID_MARKER = "[BENCH] INVALID WARNING:"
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
AUDIO_RATE_THRESHOLDS = {"Late holes": 5, "Give-ups": 2}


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
    fps_pairs: list = field(default_factory=list)
    audio_pairs: list = field(default_factory=list)
    eligible_unpaired: int = 0


def read_capture(lines):
    capture = Capture()
    samples = defaultdict(list)
    summaries = {}
    rf = defaultdict(Phase)
    audio = defaultdict(Phase)
    startup_seen = False
    active_pacing = set()
    for line in lines:
        if match := STARTUP.match(line.strip()):
            if startup_seen:
                capture.issues.append("Duplicate benchmark startup record")
            startup_seen = True
            vsync, ui_cap, legacy_cap, window = map(int, match.groups())
            if window != WINDOW_SECONDS:
                capture.issues.append(f"Expected {WINDOW_SECONDS}s A/B windows, got {window}s")
            if vsync:
                active_pacing.add("VSync active at startup")
            if ui_cap > 0 or legacy_cap:
                active_pacing.add("FPS cap active at startup")
        if line.startswith(INVALID_MARKER):
            active_pacing.add(line.removeprefix(INVALID_MARKER).strip())
        if VSYNC.search(line):
            active_pacing.add("VSync active in renderer")
        if FPS_CAP.search(line):
            active_pacing.add("FPS cap active in game")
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

    if not startup_seen:
        capture.issues.append("Missing benchmark startup record for the uncapped six-second protocol")
    capture.issues.extend(sorted(active_pacing))

    # Match 0/1, 2/3, and so on independently in each log. Short gameplay
    # windows near load screens, menus, or exit cannot supply either side.
    eligible = {}
    for phase, (frames, mean_ms, slow) in summaries.items():
        values = samples[phase]
        wall_ms = sum(values)
        if len(values) != frames or not wall_ms:
            capture.issues.append(f"Phase {phase} has {len(values)} frame samples for {frames} frames")
            continue
        if abs(wall_ms / frames - mean_ms) > 0.005001 or slow > frames:
            capture.issues.append(f"Phase {phase} has inconsistent ABFPS totals")
            continue
        if wall_ms >= MIN_WORLD_MS:
            eligible[phase] = (wall_ms, frames, slow)

    for even in sorted(eligible):
        odd = even + 1
        if even % 2 or odd not in eligible:
            continue
        fps = []
        for phase, stats in zip((even, odd), capture.phases):
            wall_ms, frames, slow = eligible[phase]
            stats.frames += frames
            stats.samples.extend(samples[phase])
            stats.slow += slow
            stats.merge(rf[phase])
            stats.merge(audio[phase])
            fps.append(frames * 1000 / wall_ms)
        capture.fps_pairs.append(tuple(fps))
        if audio[even].audio_ms and audio[odd].audio_ms:
            capture.audio_pairs.append((audio[even], audio[odd]))
    capture.eligible_unpaired = len(eligible) - 2 * len(capture.fps_pairs)
    return capture


def coverage_issues(capture):
    issues = []
    for parity, stats in enumerate(capture.phases):
        if not (stats.frames and stats.rf_frames and stats.audio_ms):
            issues.append(f"Parity {parity} is missing paired ABFPS samples, RFBOUND, or phase-tagged audio")
    if len(capture.fps_pairs) < 2:
        issues.append("At least two adjacent window pairs are required for a confidence interval")
    if len(capture.audio_pairs) < 2:
        issues.append("At least two adjacent window pairs with audio are required")
    return issues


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
        **{
            f"{name}/min": phase.audio_errors[name] * 60_000 / phase.audio_ms if phase.audio_ms else None
            for name in AUDIO_ERRORS
        },
    }


def paired_interval(pairs):
    differences = [on - off for off, on in pairs]
    if len(differences) < 2:
        return None
    df = len(differences) - 1
    critical = T_CRITICAL_95[min(df, len(T_CRITICAL_95)) - 1]
    if df >= 120:
        critical = 1.979931
    elif df >= 60:
        critical = 2.000298
    elif df >= 40:
        critical = 2.021076
    average = mean(differences)
    spread = stdev(differences)
    margin = critical * spread / math.sqrt(len(differences))
    return average, average - margin, average + margin, spread


def paired_audio(pairs):
    results = {}
    if len(pairs) < 2:
        return results
    for name in AUDIO_ERRORS:
        rates = [
            (off.audio_errors[name] * 60_000 / off.audio_ms,
             on.audio_errors[name] * 60_000 / on.audio_ms)
            for off, on in pairs
        ]
        extra_events = sum(
            on.audio_errors[name] - off.audio_errors[name] * on.audio_ms / off.audio_ms
            for off, on in pairs
        )
        interval = paired_interval(rates)
        threshold = AUDIO_RATE_THRESHOLDS.get(name)
        regressed = extra_events >= 3 - 1e-9 and (threshold is None or interval[1] > threshold)
        results[name] = (interval, extra_events, regressed)
    return results


def verdict(capture, off, on, interval, audio, *, informational=False):
    if capture.issues or coverage_issues(capture):
        return "INVALID", []
    reasons = []
    if interval[1] <= 0:
        reasons.append("paired FPS 95% CI lower bound is not above 0")
    if not informational and on["Frame p99 (ms)"] - off["Frame p99 (ms)"] > 0.5 + 1e-9:
        reasons.append("p99 rose by more than 0.5 ms")
    if worse := [name for name, (_, _, regressed) in audio.items() if regressed]:
        reasons.append("audio error rates exceeded tolerance for " + ", ".join(worse))
    if sum(capture.checks.values()):
        reasons.append("CHECK mismatches")
    return ("FAIL" if reasons else "PASS"), reasons


def format_value(value, signed=False):
    if value is None:
        return "N/A"
    sign = "+" if signed else ""
    return format(value, sign + ("d" if isinstance(value, int) else ".2f"))


def render(capture, *, informational=False):
    off, on = map(metrics, capture.phases)
    table = ["| Metric | Phase 0 | Phase 1 | Delta (1 - 0) |", "|---|---:|---:|---:|"]
    for name, left in off.items():
        right = on[name]
        delta = None if left is None or right is None else right - left
        table.append(
            f"| {name} | {format_value(left)} | {format_value(right)} | {format_value(delta, True)} |"
        )
    interval = paired_interval(capture.fps_pairs)
    table.append(
        f"\nAdjacent 0/1 window pairs: {len(capture.fps_pairs)}. "
        f"Eligible windows without a partner: {capture.eligible_unpaired}."
    )
    if interval:
        difference, lower, upper, spread = interval
        percent = 100 * difference / mean(off_fps for off_fps, _ in capture.fps_pairs)
        table.append(
            f"Paired mean FPS difference: {difference:+.3f} FPS ({percent:+.2f}%). "
            f"95% CI [{lower:+.3f}, {upper:+.3f}] FPS. Pair-difference SD: {spread:.3f} FPS."
        )
    if not informational and off["RFBOUND frames"] and on["RFBOUND frames"]:
        fps = 1000 * sum(phase.frames for phase in capture.phases) / sum(
            sum(phase.samples) for phase in capture.phases
        )
        fifo_share = (off["FIFO-walk"] + on["FIFO-walk"]) / (off["RFBOUND frames"] + on["RFBOUND frames"])
        label = "Route consistency" if 36 <= fps <= 44 and fifo_share >= 0.5 else "Route consistency warning"
        table.append(
            f"{label}: pooled {fps:.2f} FPS, FIFO-walk {fifo_share:.1%} "
            "(current-area reference band: 36–44 FPS and at least 50% FIFO-walk)."
        )
    checks = ", ".join(f"{tag} {count}" for tag, count in sorted(capture.checks.items()))
    table.append(f"\nCHECK mismatches: {sum(capture.checks.values())}" + (f" ({checks})" if checks else ""))
    audio = paired_audio(capture.audio_pairs)
    status, reasons = verdict(capture, off, on, interval, audio, informational=informational)
    audio_status = "insufficient telemetry"
    if audio:
        audio_status = "regressed" if any(regressed for _, _, regressed in audio.values()) else "within tolerance"
        table.append(f"Paired audio error rates ({len(capture.audio_pairs)} pairs):")
        for name, ((difference, lower, upper, _), extra, _) in audio.items():
            table.append(
                f"- {name}: {difference:+.2f}/min, 95% CI [{lower:+.2f}, {upper:+.2f}]/min. "
                f"Rate-adjusted extra events: {extra:+.2f}."
            )
    table.append(f"Audio health: {audio_status}.")
    table.extend(f"- {issue}" for issue in [*capture.issues, *coverage_issues(capture)])
    label = "Informational verdict" if informational else "Verdict"
    table.append(f"\n**{label}: {status}**" + (f" ({', '.join(reasons)})" if reasons else ""))
    return "\n".join(table), status == "PASS"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", metavar="bench.err.log", type=Path, nargs="+")
    args = parser.parse_args()
    pooled = Capture()
    for path in args.logs:
        try:
            with path.open(encoding="utf-8-sig", errors="replace") as log:
                capture = read_capture(log)
        except OSError as error:
            parser.error(str(error))
        if len(args.logs) > 1:
            report, _ = render(capture, informational=True)
            print(f"### {path.name} (informational)\n\n{report}\n")
        for total, phase in zip(pooled.phases, capture.phases):
            total.merge(phase)
        pooled.checks.update(capture.checks)
        pooled.fps_pairs.extend(capture.fps_pairs)
        pooled.audio_pairs.extend(capture.audio_pairs)
        pooled.eligible_unpaired += capture.eligible_unpaired
        pooled.issues.extend(f"{path.name}: {issue}" for issue in capture.issues)
    report, passed = render(pooled)
    print(f"### Pooled\n\n{report}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
