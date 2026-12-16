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
RFBOUND3 = re.compile(
    rf"\[RFBOUND3\].*?({NUMBER}) puts drained/frame,.*?inside the FIFO walk ({NUMBER}) ms"
    rf"(?: \| phase (\d+) frames (\d+) puts (\d+) walk_total_ms ({NUMBER}) draws (\d+))?"
)
DIAG_LINE = re.compile(r"^\[(TWDECOMP|FIFOPROF|TEXCHURN|DRAWPREP_MT)\] ")
DIAG_FIELDS = {
    "TWDECOMP": {"frames", "wid", "exec", "pickup", "idle", "unknown", "total",
                 "classified", "other", "nonmain", "accounted"},
    "FIFOPROF": {"puts", "known", "method", "vertex", "constants", "texture", "pipeline", "record", "other"},
    "TEXCHURN": {"frames", "hashed", "changed", "unchanged", "fresh", "unused",
                 "checks", "valid", "potential", "stale_epoch"},
    "DRAWPREP_MT": {"frames", "drains", "draws", "min_batch_draws",
                    "b1", "b2_7", "b8_15", "b16_63", "b64p", "median",
                    "dw1", "dw2_7", "dw8_15", "dw16_63", "dw64p",
                    "dr_sync", "dr_merge", "dr_arrays", "dr_clear", "dr_split", "dr_cap", "dr_phase", "dr_other",
                    "snap_bytes", "full_cb", "snap_ms",
                    "drain_wait_ms", "merge_ms", "worker_busy_ms", "worker_spin_ms", "dup_miss",
                    "fb_imm", "fb_prim", "fb_vf", "fb_merge", "fb_cap", "fb_inact", "fb_arrays"},
}
FIFO_BUCKETS = ("method", "vertex", "constants", "texture", "pipeline", "record", "other")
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
class Diagnostic:
    totals: Counter = field(default_factory=Counter)
    problems: list = field(default_factory=list)

    def add(self, key, count, fields):
        for name, value in fields.items():
            self.totals[key, name] += value
        self.totals[key, "samples"] += count

    def merge(self, other):
        self.totals.update(other.totals)
        self.problems.extend(other.problems)


def outside_budget(actual, expected):
    return abs(actual - expected) > max(0.0001, abs(expected) * 0.05)


def record_diagnostics(output, phase, rows, rf, walk):
    if walk:
        output.add("RFBOUND3", walk["frames"], {
            "walk": walk["ms"], "puts": walk["puts"], "draws": walk["draws"],
            "draw_frames": walk["draw_frames"],
        })
    for tool, item in rows:
        if tool == "TWDECOMP":
            n = item["frames"]
            if "wid" in item:
                output.add(f"w{int(item['wid'])}", n, {
                    k: item[k] * n for k in ("exec", "pickup", "idle", "unknown")
                })
                continue
            output.add(tool, n, {k: item[k] * n for k in (
                "total", "classified", "unknown", "other", "nonmain", "accounted"
            )})
            explained = sum(item[k] for k in ("classified", "unknown", "other", "nonmain"))
            workload = [row for tag, row in rows if tag == tool and "wid" in row]
            detail = sum(sum(row[k] for k in ("exec", "pickup", "idle")) * row["frames"] for row in workload)
            unresolved = sum(row["unknown"] * row["frames"] for row in workload)
            if (outside_budget(explained, item["total"]) or outside_budget(explained, item["accounted"])
                    or outside_budget(detail, item["classified"] * n)
                    or outside_budget(unresolved, item["unknown"] * n)):
                output.problems.append(f"Phase {phase} TWDECOMP accounting gap exceeds 5% of task-wait")
            if rf.rf_frames == n and outside_budget(item["total"] * n, rf.rf_times["Task-wait (all)"]):
                output.problems.append(f"Phase {phase} TWDECOMP total differs from RFBOUND tw(all) by more than 5%")
        elif tool == "FIFOPROF":
            n = item["puts"]
            fields = {k: item[k] for k in (*FIFO_BUCKETS, "known")}
            if walk and walk["puts"]:
                # FIFO and renderer publish on different threads. Normalize
                # matched puts by the same phase's observed puts/world frame.
                fields["world_frames"] = n * walk["frames"] / walk["puts"]
                fields.update({f"world_{k}": fields[k] for k in (*FIFO_BUCKETS, "known")})
            output.add(tool, n, fields)
            if outside_budget(sum(item[k] for k in FIFO_BUCKETS), item["known"]):
                output.problems.append(f"Phase {phase} FIFOPROF self times differ from matched RFBOUND3 walk by more than 5%")
            if walk and walk["puts"] == n and outside_budget(item["known"], walk["ms"]):
                output.problems.append(f"Phase {phase} FIFOPROF total differs from reported RFBOUND3 walk by more than 5%")
        elif tool == "DRAWPREP_MT":
            n = item["frames"]
            d = item["drains"]
            fb_active = sum(item[k] for k in ("fb_imm", "fb_prim", "fb_vf", "fb_merge", "fb_cap", "fb_arrays"))
            output.add(tool, n, {
                "drains": d,
                "draws": item["draws"],
                "active_total": item["draws"] + fb_active,
                "queued_pct": 100.0 * item["draws"],
                "min_batch_pct": 100.0 * item["min_batch_draws"],
                "b1_pct": 100.0 * item["b1"],
                "b2_7_pct": 100.0 * item["b2_7"],
                "b8_15_pct": 100.0 * item["b8_15"],
                "b16_63_pct": 100.0 * item["b16_63"],
                "b64p_pct": 100.0 * item["b64p"],
                "dw1_pct": 100.0 * item.get("dw1", 0.0),
                "dw2_7_pct": 100.0 * item.get("dw2_7", 0.0),
                "dw8_15_pct": 100.0 * item.get("dw8_15", 0.0),
                "dw16_63_pct": 100.0 * item.get("dw16_63", 0.0),
                "dw64p_pct": 100.0 * item.get("dw64p", 0.0),
                "dr_sync": item.get("dr_sync", 0.0),
                "dr_merge": item.get("dr_merge", 0.0),
                "dr_arrays": item.get("dr_arrays", 0.0),
                "dr_clear": item.get("dr_clear", 0.0),
                "dr_split": item.get("dr_split", 0.0),
                "dr_cap": item.get("dr_cap", 0.0),
                "dr_phase": item.get("dr_phase", 0.0),
                "dr_other": item.get("dr_other", 0.0),
                "median_weighted": item["median"] * d,
                "snap_kb": item["snap_bytes"] / 1024.0,
                "full_cb": item["full_cb"],
                "snap_ms": item["snap_ms"],
                "drain_wait_ms": item.get("drain_wait_ms", 0.0),
                "merge_ms": item.get("merge_ms", 0.0),
                "worker_busy_ms": item.get("worker_busy_ms", 0.0),
                "worker_spin_ms": item.get("worker_spin_ms", 0.0),
                "dup_miss": item.get("dup_miss", 0.0),
                "fb_imm": item["fb_imm"],
                "fb_prim": item["fb_prim"],
                "fb_vf": item["fb_vf"],
                "fb_merge": item["fb_merge"],
                "fb_cap": item["fb_cap"],
                "fb_inact": item["fb_inact"],
                "fb_arrays": item["fb_arrays"],
            })
        else:
            output.add(tool, item["frames"], {k: v for k, v in item.items() if k != "frames"})
            if (item["hashed"] != sum(item[k] for k in ("changed", "unchanged", "fresh", "unused"))
                    or item["checks"] != item["changed"] + item["unchanged"]
                    or not item["valid"] <= item["potential"] <= item["unchanged"]
                    or item["stale_epoch"] > item["checks"]):
                output.problems.append(f"Phase {phase} TEXCHURN checksum counts do not balance")


@dataclass
class Capture:
    phases: tuple = field(default_factory=lambda: (Phase(), Phase()))
    checks: Counter = field(default_factory=Counter)
    issues: list = field(default_factory=list)
    fps_pairs: list = field(default_factory=list)
    audio_pairs: list = field(default_factory=list)
    eligible_unpaired: int = 0
    diagnostic: tuple = field(default_factory=lambda: (Diagnostic(), Diagnostic()))
    diagnostic_requested: bool = False


def read_capture(lines):
    capture = Capture()
    samples = defaultdict(list)
    summaries = {}
    rf = defaultdict(Phase)
    audio = defaultdict(Phase)
    diag_rows = defaultdict(list)
    walks = defaultdict(Counter)
    previous_rf = None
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
            previous_rf = (int(phase), frames)
            stats = rf[int(phase)]
            stats.rf_frames += frames
            stats.rf_classes.update(dict(zip(RF_CLASSES, map(int, values[:4]))))
            stats.rf_times.update(
                {name: float(value) * frames for name, value in zip(RF_TIMES, values[4:])}
            )
        if match := RFBOUND3.search(line):
            per_frame, per_put_ms, phase, frames, puts, walk_ms, draws = match.groups()
            if phase is None and previous_rf:
                phase, frames = previous_rf
                puts = round(float(per_frame) * frames)
                walk_ms = puts * float(per_put_ms)
            if phase is not None:
                stats = walks[int(phase)]
                stats["frames"] += int(frames)
                stats["puts"] += int(puts)
                stats["ms"] += float(walk_ms)
                if draws is not None:
                    stats["draws"] += int(draws)
                    stats["draw_frames"] += int(frames)
        if line.startswith("[DIAG]"):
            capture.diagnostic_requested = True
        if match := DIAG_LINE.match(line):
            tool = match[1]
            if tool in ("TWDECOMP", "FIFOPROF", "TEXCHURN"):
                capture.diagnostic_requested = True
            fields = dict(re.findall(rf"(\w+)=({NUMBER})", line[match.end():]))
            if "phase" not in fields:
                continue
            phase = int(fields.pop("phase"))
            if not fields.keys() <= DIAG_FIELDS[tool]:
                continue
            required = DIAG_FIELDS[tool]
            if tool == "TWDECOMP":
                required = ({"frames", "wid", "exec", "pickup", "idle", "unknown"} if "wid" in fields else
                            {"frames", "total", "classified", "unknown", "other", "nonmain", "accounted"})
            if fields.keys() == required:
                diag_rows[phase].append((tool, {k: float(v) for k, v in fields.items()}))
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
            record_diagnostics(capture.diagnostic[phase & 1], phase, diag_rows[phase], rf[phase], walks[phase])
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


def diagnostics_report(capture):
    off, on = capture.diagnostic
    metrics = [
        ("RFBOUND3 FIFO walk (ms/world frame)", "RFBOUND3", "walk", "samples"),
        ("RFBOUND3 FIFO walk (ms/drained put)", "RFBOUND3", "walk", "puts"),
        ("RFBOUND3 drained puts/world frame", "RFBOUND3", "puts", "samples"),
        ("Draws/world frame", "RFBOUND3", "draws", "draw_frames"),
    ]
    for wid in (2, 6, 9):
        metrics.extend((f"TWDECOMP w{wid} {key} (ms/frame)", f"w{wid}", key, "samples")
                       for key in ("exec", "pickup", "idle", "unknown"))
    metrics.extend((f"TWDECOMP {key} (ms/frame)", "TWDECOMP", key, "samples")
                   for key in ("total", "classified", "unknown", "other", "nonmain", "accounted"))
    metrics.extend((f"FIFOPROF {key} (ms/drained put)", "FIFOPROF", key, "samples")
                   for key in (*FIFO_BUCKETS, "known"))
    metrics.extend((f"FIFOPROF {key} (ms/world frame, normalized)", "FIFOPROF", f"world_{key}", "world_frames")
                   for key in (*FIFO_BUCKETS, "known"))
    metrics.extend((f"TEXCHURN {key}/frame", "TEXCHURN", key, "samples")
                   for key in ("hashed", "changed", "unchanged", "fresh", "unused", "valid", "potential", "stale_epoch"))
    metrics.extend([
        ("DRAWPREP_MT drains/frame", "DRAWPREP_MT", "drains", "samples"),
        ("DRAWPREP_MT draws/frame", "DRAWPREP_MT", "draws", "samples"),
        ("DRAWPREP_MT queued share of active draws (%)", "DRAWPREP_MT", "queued_pct", "active_total"),
        ("DRAWPREP_MT median draws/drain", "DRAWPREP_MT", "median_weighted", "drains"),
        ("DRAWPREP_MT draws in >= min_batch (%)", "DRAWPREP_MT", "min_batch_pct", "draws"),
        ("DRAWPREP_MT hist 1 (%)", "DRAWPREP_MT", "b1_pct", "drains"),
        ("DRAWPREP_MT hist 2-7 (%)", "DRAWPREP_MT", "b2_7_pct", "drains"),
        ("DRAWPREP_MT hist 8-15 (%)", "DRAWPREP_MT", "b8_15_pct", "drains"),
        ("DRAWPREP_MT hist 16-63 (%)", "DRAWPREP_MT", "b16_63_pct", "drains"),
        ("DRAWPREP_MT hist 64+ (%)", "DRAWPREP_MT", "b64p_pct", "drains"),
        ("DRAWPREP_MT draw-weighted 1 (%)", "DRAWPREP_MT", "dw1_pct", "draws"),
        ("DRAWPREP_MT draw-weighted 2-7 (%)", "DRAWPREP_MT", "dw2_7_pct", "draws"),
        ("DRAWPREP_MT draw-weighted 8-15 (%)", "DRAWPREP_MT", "dw8_15_pct", "draws"),
        ("DRAWPREP_MT draw-weighted 16-63 (%)", "DRAWPREP_MT", "dw16_63_pct", "draws"),
        ("DRAWPREP_MT draw-weighted 64+ (%)", "DRAWPREP_MT", "dw64p_pct", "draws"),
        ("DRAWPREP_MT drains rsx_vtx_sync/frame", "DRAWPREP_MT", "dr_sync", "samples"),
        ("DRAWPREP_MT drains merge/frame", "DRAWPREP_MT", "dr_merge", "samples"),
        ("DRAWPREP_MT drains draw_arrays/frame", "DRAWPREP_MT", "dr_arrays", "samples"),
        ("DRAWPREP_MT drains clear/frame", "DRAWPREP_MT", "dr_clear", "samples"),
        ("DRAWPREP_MT drains split/frame", "DRAWPREP_MT", "dr_split", "samples"),
        ("DRAWPREP_MT drains cap/frame", "DRAWPREP_MT", "dr_cap", "samples"),
        ("DRAWPREP_MT drains phase/frame", "DRAWPREP_MT", "dr_phase", "samples"),
        ("DRAWPREP_MT drains other/frame", "DRAWPREP_MT", "dr_other", "samples"),
        ("DRAWPREP_MT snapshot KB/frame", "DRAWPREP_MT", "snap_kb", "samples"),
        ("DRAWPREP_MT full 8KB const copies/frame", "DRAWPREP_MT", "full_cb", "samples"),
        ("DRAWPREP_MT snapshot emit (ms/frame)", "DRAWPREP_MT", "snap_ms", "samples"),
        ("DRAWPREP_MT drain wait (ms/frame)", "DRAWPREP_MT", "drain_wait_ms", "samples"),
        ("DRAWPREP_MT merge (ms/frame)", "DRAWPREP_MT", "merge_ms", "samples"),
        ("DRAWPREP_MT worker busy (ms/frame)", "DRAWPREP_MT", "worker_busy_ms", "samples"),
        ("DRAWPREP_MT worker spin (ms/frame)", "DRAWPREP_MT", "worker_spin_ms", "samples"),
        ("DRAWPREP_MT dup miss/frame", "DRAWPREP_MT", "dup_miss", "samples"),
        ("DRAWPREP_MT fb imm/frame", "DRAWPREP_MT", "fb_imm", "samples"),
        ("DRAWPREP_MT fb prim/frame", "DRAWPREP_MT", "fb_prim", "samples"),
        ("DRAWPREP_MT fb !vf_ok/frame", "DRAWPREP_MT", "fb_vf", "samples"),
        ("DRAWPREP_MT fb merge/frame", "DRAWPREP_MT", "fb_merge", "samples"),
        ("DRAWPREP_MT fb cap/frame", "DRAWPREP_MT", "fb_cap", "samples"),
        ("DRAWPREP_MT fb inactive/frame", "DRAWPREP_MT", "fb_inact", "samples"),
        ("DRAWPREP_MT fb draw_arrays/frame", "DRAWPREP_MT", "fb_arrays", "samples"),
    ])
    rows = []
    for label, group, key, divisor in metrics:
        values = [d.totals[group, key] / d.totals[group, divisor] if d.totals[group, divisor] else None
                  for d in capture.diagnostic]
        if any(v is not None for v in values):
            rows.append(f"| {label} | {format_value(values[0])} | {format_value(values[1])} |")
    lines = ["", "| Diagnostic | Phase 0 | Phase 1 |", "|---|---:|---:|", *rows] if rows else []
    if not capture.diagnostic_requested:
        return lines
    problems = [*off.problems, *on.problems]
    for group in ("TWDECOMP", "FIFOPROF", "TEXCHURN"):
        if not on.totals[group, "samples"]:
            problems.append(f"{group} has no matched phase-1 coverage")
    lines.append("\nDiagnostic accounting: " + ("FAILED or incomplete." if problems else "within tolerance."))
    lines.extend(f"- {problem}" for problem in problems)
    known = on.totals["TWDECOMP", "total"]
    if known:
        coverage = on.totals["TWDECOMP", "classified"] / known
        lines.append(f"TWDECOMP w2/w6/w9 classified coverage of tw(all): {coverage:.1%}.")
        if coverage < 0.95:
            lines.append("Other, non-main, and unresolved waits are shown separately. Use the per-workload split only for classified time.")
    intvl = paired_interval(capture.fps_pairs)
    if intvl:
        cost = -100 * intvl[0] / mean(fps for fps, _ in capture.fps_pairs)
        lines.append(f"Instrumentation FPS cost (ON vs OFF): {cost:+.2f}%.")
        if cost > 3:
            lines.append("Instrumentation cost exceeds 3%. Discount the timings and confirm conclusions with lighter instrumentation.")
    return lines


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
    table.extend(diagnostics_report(capture))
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
        pooled.diagnostic_requested |= capture.diagnostic_requested
        for total, stats in zip(pooled.diagnostic, capture.diagnostic):
            total.merge(stats)
        pooled.audio_pairs.extend(capture.audio_pairs)
        pooled.eligible_unpaired += capture.eligible_unpaired
        pooled.issues.extend(f"{path.name}: {issue}" for issue in capture.issues)
    report, passed = render(pooled)
    print(f"### Pooled\n\n{report}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
