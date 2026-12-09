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

    def test_pools_completed_phases_and_omits_mixed_audio_windows(self):
        capture = bench.read_capture(self.lines)
        off, on = map(bench.metrics, capture.phases)
        self.assertEqual((off["World frames"], on["World frames"]), (60, 30))
        self.assertAlmostEqual(off["Mean FPS"], 60_000 / 1250)
        self.assertEqual(off["Frame p50 (ms)"], 20)
        self.assertEqual(off["Frame p99 (ms)"], 70)
        self.assertEqual(off["Frames > 50 ms"], 1)
        self.assertEqual(off["RFBOUND Frame (ms)"], 21)
        self.assertEqual(off["FIFO-walk"], 50)
        self.assertEqual(off["Underrun pads"], 3)
        self.assertEqual(on["Underrun pads"], 1)
        self.assertEqual(on["Audio observed (s)"], 5)
        report, passed = bench.render(capture)
        self.assertTrue(passed)
        self.assertIn("DEMO-CHECK 0", report)
        self.assertIn("**Verdict: PASS**", report)

    def test_fails_on_check_and_audio_regression(self):
        lines = [
            row.replace("pads 1,", "pads 4,") if "phase 1 window_ms" in row else row
            for row in self.lines
        ]
        capture = bench.read_capture([*lines, "[DEMO-CHECK] mismatch at 4", "[OTHER-CHECK] mismatch"])
        report, passed = bench.render(capture)
        self.assertFalse(passed)
        self.assertIn("CHECK mismatches: 2 (DEMO-CHECK 1, OTHER-CHECK 1)", report)
        self.assertIn("Audio regressed", report)

    def test_fails_for_incomplete_samples(self):
        capture = bench.read_capture([row for row in self.lines if "[ABFRAME] phase 1:" not in row])
        report, passed = bench.render(capture)
        self.assertFalse(passed)
        self.assertIn("Phase 1 has 0 frame samples for 30 frames", report)

    def test_fps_and_p99_gates(self):
        capture = bench.read_capture(self.lines)
        off, on = map(bench.metrics, capture.phases)
        on["Mean FPS"] = off["Mean FPS"] * 1.01
        on["Frame p99 (ms)"] = off["Frame p99 (ms)"] + 0.5
        self.assertEqual(bench.verdict(capture, off, on), [])
        on["Mean FPS"] -= 0.001
        on["Frame p99 (ms)"] += 0.001
        self.assertEqual(bench.verdict(capture, off, on), [
            "FPS gain below 1%", "p99 rose by more than 0.5 ms",
        ])

    def test_isolated_cli_accepts_multiple_captures(self):
        result = subprocess.run(
            [sys.executable, "-I", str(ANALYZER), str(FIXTURE), str(FIXTURE)],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("### Pooled", result.stdout)
        self.assertIn("| World frames | 120 | 60 | -60 |", result.stdout)


if __name__ == "__main__":
    unittest.main()
