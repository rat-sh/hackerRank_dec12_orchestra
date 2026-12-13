from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "code"))

from llm_layer import UsageBudget


class UsageBudgetTests(unittest.TestCase):
    def test_uncertain_failed_attempt_is_charged_and_blocks_overspend(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            budget = UsageBudget(Path(directory) / "usage.json", cap_usd=0.02)
            call = budget.reserve("transcription", 0.015)
            budget.settle(call, None, error_type="TimeoutError")
            self.assertAlmostEqual(budget.report()["actual_or_reserved_charged_usd"], 0.015)
            with self.assertRaises(RuntimeError):
                budget.reserve("retry", 0.01)


if __name__ == "__main__":
    unittest.main()
