import importlib.util
import re
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

TOOLS = Path(__file__).resolve().parents[1]
ANALYZER = TOOLS / "bench_analyze.py"
FIXTURE = Path(__file__).with_name("fixtures") / "bench.txt"

spec = importlib.util.spec_from_file_location("bench_analyze", ANALYZER)
bench = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = bench
spec.loader.exec_module(bench)


class BenchTest(unittest.TestCase):
    def setUp(self):
        self.lines = FIXTURE.read_text(encoding="utf-8").splitlines()

    def test_matches_adjacent_complete_windows_and_ignores_mixed_audio(self):
        capture = bench.read_capture(self.lines)
        off, on = map(bench.metrics, capture.phases)
        self.assertEqual(len(capture.fps_pairs), 2)
        self.assertEqual(capture.eligible_unpaired, 1)
        self.assertEqual((off["World frames"], on["World frames"]), (260, 260))
        self.assertAlmostEqual(off["Mean FPS"], 260_000 / 10430)
        self.assertEqual(off["Frame p50 (ms)"], 40)
        self.assertEqual(off["Frame p99 (ms)"], 40)
        self.assertEqual(off["Frames > 50 ms"], 1)
        self.assertEqual(off["RFBOUND Frame (ms)"], 40)
        self.assertEqual(off["FIFO-walk"], 222)
        self.assertEqual(off["Underrun pads"], 0)
        self.assertEqual(on["Underrun pads"], 1)
        self.assertEqual(on["Audio observed (s)"], 2)
        report, passed = bench.render(capture)
        self.assertTrue(passed)
        self.assertIn("DEMO-CHECK 0", report)
        self.assertIn("Audio health: within tolerance", report)
        self.assertIn("Route consistency warning: pooled", report)
        self.assertIn("**Verdict: PASS**", report)

    def test_paired_confidence_interval(self):
        average, lower, upper, spread = bench.paired_interval([(30, 31), (32, 34), (28, 31)])
        self.assertEqual((average, spread), (2, 1))
        self.assertAlmostEqual(lower, -0.484138, places=5)
        self.assertAlmostEqual(upper, 4.484138, places=5)
        self.assertIsNone(bench.paired_interval([(30, 31)]))

    def test_retains_p99_gate_and_rejects_ci_touching_zero(self):
        capture = bench.read_capture(self.lines)
        off, on = map(bench.metrics, capture.phases)
        on["Frame p99 (ms)"] = off["Frame p99 (ms)"] + 0.5
        self.assertEqual(bench.verdict(capture, off, on, (1, 0.001, 2), {}), ("PASS", []))
        on["Frame p99 (ms)"] += 0.001
        self.assertEqual(bench.verdict(capture, off, on, (1, 0, 2), {}), ("FAIL", [
            "paired FPS 95% CI lower bound is not above 0", "p99 rose by more than 0.5 ms",
        ]))

    def test_fails_on_check_mismatch(self):
        capture = bench.read_capture([*self.lines, "[DEMO-CHECK] mismatch at 4", "[OTHER-CHECK] mismatch"])
        report, passed = bench.render(capture)
        self.assertFalse(passed)
        self.assertIn("CHECK mismatches: 2 (DEMO-CHECK 1, OTHER-CHECK 1)", report)

    def test_eight_extra_underrun_pads_across_on_windows_fail(self):
        lines = [
            row.replace("pads 1,", "pads 7,") if "phase 1 window_ms" in row else
            row.replace("pads 0,", "pads 1,") if "phase 3 window_ms" in row else row
            for row in self.lines
        ]
        capture = bench.read_capture(lines)
        interval, extra, regressed = bench.paired_audio(capture.audio_pairs)["Underrun pads"]
        self.assertLess(interval[1], 0)
        self.assertEqual(extra, 8)
        self.assertTrue(regressed)
        report, passed = bench.render(capture)
        self.assertFalse(passed)
        self.assertIn("**Verdict: FAIL** (audio error rates exceeded tolerance for Underrun pads)", report)

    def test_audio_rate_adjustment_and_pad_threshold(self):
        def window(pads, minutes=1):
            phase = bench.Phase(audio_ms=minutes * 60_000)
            phase.audio_errors["Underrun pads"] = pads
            return phase

        stats = bench.paired_audio([(window(5), window(10, 2))] * 3)
        self.assertEqual(stats["Underrun pads"][1:], (0, False))
        stats = bench.paired_audio([(window(5), window(11, 2))] * 3)
        self.assertEqual(stats["Underrun pads"][1:], (3, True))
        stats = bench.paired_audio([(window(5), window(11, 2))] * 2)
        self.assertEqual(stats["Underrun pads"][1:], (2, False))

    def test_late_holes_and_giveups_still_use_rate_confidence_interval(self):
        def window(count):
            phase = bench.Phase(audio_ms=60_000)
            for name in ("Late holes", "Give-ups"):
                phase.audio_errors[name] = count
            return phase

        burst = bench.paired_audio([(window(0), window(15)), (window(0), window(0))])
        steady = bench.paired_audio([(window(0), window(6))] * 2)
        for name in ("Late holes", "Give-ups"):
            self.assertFalse(burst[name][2])
            self.assertTrue(steady[name][2])

    def test_invalid_for_incomplete_samples(self):
        capture = bench.read_capture([row for row in self.lines if "[ABFRAME] phase 1:" not in row])
        report, passed = bench.render(capture)
        self.assertFalse(passed)
        self.assertIn("Phase 1 has 0 frame samples for 130 frames", report)
        self.assertIn("**Verdict: INVALID**", report)

    def test_invalid_when_pacing_is_active(self):
        for warning in (
            "[FPSCAP] v194 settings: 60 fps cap",
            "[FPSCAP] v148 frame cap 40.0 fps (INFAMOUS_FPS_CAP; paced)",
            "[FPSCAP] v148 10s: 52.00 fps (cap 60.0), 1 of 52 frames waited",
            "[FPSCAP] v150 F7 -> cap ON",
            "[D3D12] present sync interval 1 (PRESENT_VSYNC)",
            "[BENCH] INVALID WARNING: PRESENT_VSYNC=1 enabled in Settings",
        ):
            with self.subTest(warning=warning):
                report, passed = bench.render(bench.read_capture([*self.lines, warning]))
                self.assertFalse(passed)
                self.assertIn("**Verdict: INVALID**", report)
        for startup in (
            "[BENCH] startup vsync=0 fps_cap=0 legacy_cap=0 window_sec=15",
            "[BENCH] startup vsync=1 fps_cap=0 legacy_cap=0 window_sec=6",
            "[BENCH] startup vsync=0 fps_cap=30 legacy_cap=0 window_sec=6",
            "[BENCH] startup vsync=0 fps_cap=0 legacy_cap=1 window_sec=6",
            "",
        ):
            with self.subTest(startup=startup):
                report, _ = bench.render(bench.read_capture([startup, *self.lines[1:]]))
                self.assertIn("**Verdict: INVALID**", report)

    def test_isolated_cli_pools_pairs_without_crossing_capture_boundaries(self):
        result = subprocess.run(
            [sys.executable, "-I", str(ANALYZER), str(FIXTURE), str(FIXTURE)],
            capture_output=True, text=True, check=True,
        )
        pooled = result.stdout.split("### Pooled")[1]
        self.assertIn("| World frames | 520 | 520 | +0 |", pooled)
        self.assertIn("Adjacent 0/1 window pairs: 4.", pooled)

    def test_only_pooled_p99_can_fail_the_comparison(self):
        lines = []
        for row in self.lines:
            if re.fullmatch(r"\[ABFRAME\] phase [13]: 38\.000000 38\.000000", row):
                row = row.replace("38.000000", "50.000000")
            if row.startswith(("[ABFPS] phase 1 ", "[ABFPS] phase 3 ")):
                row = row.replace("26.32 fps, mean 38.00 ms", "26.19 fps, mean 38.18 ms")
            lines.append(row)
        run = bench.read_capture(lines)
        off, on = map(bench.metrics, run.phases)
        self.assertEqual(on["Frame p99 (ms)"] - off["Frame p99 (ms)"], 10)
        informational, _ = bench.render(run, informational=True)
        self.assertNotIn("p99 rose by", informational)

        with TemporaryDirectory() as tmp:
            unusual = Path(tmp) / "p99-spike.txt"
            unusual.write_text("\n".join(lines) + "\n", encoding="utf-8")
            command = [sys.executable, "-I", str(ANALYZER)]
            result = subprocess.run([*command, str(unusual), str(FIXTURE)], capture_output=True, text=True, check=True)
            self.assertIn("**Informational verdict:", result.stdout.split("### Pooled")[0])
            self.assertIn("**Verdict: PASS**", result.stdout.split("### Pooled")[1])
            result = subprocess.run([*command, str(unusual)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("p99 rose by more than 0.5 ms", result.stdout)

    def test_diagnostic_fixture_reports_per_phase_and_checks_known_totals(self):
        rows = FIXTURE.with_name("diag.txt").read_text(encoding="utf-8").splitlines()
        baseline_result = bench.render(bench.read_capture(self.lines))[1]
        capture = bench.read_capture([*self.lines, *rows])
        report, verdict = bench.render(capture)
        self.assertEqual(verdict, baseline_result)
        self.assertIn("| RFBOUND3 FIFO walk (ms/world frame) | 23.00 | 24.00 |", report)
        self.assertIn("| Draws/world frame | 15000.00 | 16000.00 |", report)
        self.assertIn("| TWDECOMP w6 exec (ms/frame) | N/A | 3.00 |", report)
        self.assertIn("| FIFOPROF vertex (ms/world frame, normalized) | N/A | 6.00 |", report)
        self.assertIn("| TEXCHURN changed/frame | N/A | 100.00 |", report)
        self.assertIn("Diagnostic accounting: within tolerance.", report)
        self.assertIn("Instrumentation FPS cost", report)
        capture.fps_pairs = [(40, 38)] * 2
        self.assertIn("Instrumentation cost exceeds 3%", bench.render(capture)[0])

    def test_diagnostic_accounting_flags_gaps_without_changing_gates(self):
        rows = FIXTURE.with_name("diag.txt").read_text(encoding="utf-8").splitlines()
        rows = [
            row.replace("accounted=8.000000", "accounted=7.000000")
               .replace("other=520.000000", "other=300.000000")
               .replace("hashed=130000", "hashed=129999")
            for row in rows
        ]
        report, verdict = bench.render(bench.read_capture([*self.lines, *rows]))
        self.assertTrue(verdict)
        self.assertIn("TWDECOMP accounting gap exceeds 5%", report)
        self.assertIn("FIFOPROF self times differ", report)
        self.assertIn("TEXCHURN checksum counts do not balance", report)

    def test_drawprep_mt_telemetry_parses_without_requiring_phase1_diag(self):
        dp_line = (
            "[DRAWPREP_MT] phase=1 frames=100 drains=2000 draws=90000 min_batch_draws=72000 "
            "b1=200 b2_7=400 b8_15=300 b16_63=600 b64p=500 median=24 "
            "dw1=200 dw2_7=1800 dw8_15=3000 dw16_63=20000 dw64p=65000 "
            "dr_sync=500 dr_merge=800 dr_arrays=400 dr_clear=200 dr_split=0 dr_cap=0 dr_phase=50 dr_other=50 "
            "snap_bytes=104857600 full_cb=500 snap_ms=45.000000 "
            "drain_wait_ms=12.000000 merge_ms=18.000000 worker_busy_ms=600.000000 worker_spin_ms=5.000000 dup_miss=40 "
            "fb_imm=100 fb_prim=200 fb_vf=0 fb_merge=300 fb_cap=0 fb_inact=0 fb_arrays=9400"
        )
        report, verdict = bench.render(bench.read_capture([*self.lines, dp_line]))
        self.assertTrue(verdict)
        self.assertIn("| DRAWPREP_MT drains/frame | N/A | 20.00 |", report)
        self.assertIn("| DRAWPREP_MT queued share of active draws (%) | N/A | 90.00 |", report)
        self.assertIn("| DRAWPREP_MT median draws/drain | N/A | 24.00 |", report)
        self.assertIn("| DRAWPREP_MT draws in >= min_batch (%) | N/A | 80.00 |", report)
        self.assertIn("| DRAWPREP_MT draw-weighted 64+ (%) | N/A | 72.22 |", report)
        self.assertIn("| DRAWPREP_MT drains merge/frame | N/A | 8.00 |", report)
        self.assertIn("| DRAWPREP_MT snapshot KB/frame | N/A | 1024.00 |", report)
        self.assertIn("| DRAWPREP_MT full 8KB const copies/frame | N/A | 5.00 |", report)
        self.assertIn("| DRAWPREP_MT snapshot emit (ms/frame) | N/A | 0.45 |", report)
        self.assertIn("| DRAWPREP_MT drain wait (ms/frame) | N/A | 0.12 |", report)
        self.assertIn("| DRAWPREP_MT merge (ms/frame) | N/A | 0.18 |", report)
        self.assertIn("| DRAWPREP_MT worker busy (ms/frame) | N/A | 6.00 |", report)
        self.assertIn("| DRAWPREP_MT dup miss/frame | N/A | 0.40 |", report)
        self.assertIn("| DRAWPREP_MT fb draw_arrays/frame | N/A | 94.00 |", report)
        self.assertNotIn("Diagnostic accounting: FAILED", report)


if __name__ == "__main__":
    unittest.main()
