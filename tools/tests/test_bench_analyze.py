import importlib.util
from pathlib import Path
import subprocess
import sys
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
        self.assertIn("Dense-route target: met", report)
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

    def test_fails_on_check_and_material_audio_regression(self):
        lines = [
            row.replace("pads 1,", "pads 4,") if "phase 1 window_ms" in row else
            row.replace("pads 0,", "pads 4,") if "phase 3 window_ms" in row else row
            for row in self.lines
        ]
        capture = bench.read_capture([*lines, "[DEMO-CHECK] mismatch at 4", "[OTHER-CHECK] mismatch"])
        report, passed = bench.render(capture)
        self.assertFalse(passed)
        self.assertIn("CHECK mismatches: 2 (DEMO-CHECK 1, OTHER-CHECK 1)", report)
        self.assertIn("audio error rates exceeded tolerance for Underrun pads", report)

    def test_audio_uses_exposure_and_tolerates_bursts_and_small_increases(self):
        def window(pads, minutes=1):
            phase = bench.Phase(audio_ms=minutes * 60_000)
            phase.audio_errors["Underrun pads"] = pads
            return phase

        # Three paired windows with equal normalized error rates.
        stats = bench.paired_audio([(window(5), window(10, 2))] * 3)
        self.assertFalse(stats["Underrun pads"][1])
        # A short-lived spike has a high mean, but does not clear the lower bound.
        stats = bench.paired_audio([(window(0), window(15)), (window(0), window(0))])
        self.assertFalse(stats["Underrun pads"][1])
        # A steady, small rate increase stays below the practical threshold.
        stats = bench.paired_audio([(window(0), window(1))] * 3)
        self.assertFalse(stats["Underrun pads"][1])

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


if __name__ == "__main__":
    unittest.main()
