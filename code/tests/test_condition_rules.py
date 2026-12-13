from __future__ import annotations

from pathlib import Path
import sys
import unittest
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "code"))

from condition_rules import (apply_allocation_constraints, apply_minimum_outcome_conditions,
                             validate_allocation_conditions)


class AllocationConditionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.limit = SimpleNamespace(
            source_id="ad-limit-x", reason="Signed limit: supports up to $40 of additional spend. Do not fund ad_2.",
            effective_on="2026-01-02", reported_on="2026-01-02", ad_id="ad_1", scope_id="scope_1",
            fundable=True)
        self.request = {"as_of": "2026-01-03"}
        self.sources = [{"source_id": "question", "text": "Require at least 11 confirmed outcomes before funding."},
                        {"source_id": "ad-limit-x", "text": self.limit.reason}]
        self.candidate_ids = {"ad_1", "ad_2", "scope_1"}

    def test_exact_quote_validation_and_allowlist_reject_tampering(self) -> None:
        source_text = self.sources[0]["text"]
        quote = source_text
        proposal = {"source_id": "question", "exact_quote": quote, "start": 0, "end": len(quote),
                    "condition_type": "minimum_confirmed_outcomes", "target_ids": ["ad_1"],
                    "value": 11, "unit": "outcomes"}
        cap_quote = "supports up to $40 of additional spend"
        cap_start = self.limit.reason.index(cap_quote)
        cap = {"source_id": "ad-limit-x", "exact_quote": cap_quote, "start": cap_start,
               "end": cap_start + len(cap_quote), "condition_type": "spend_cap_usd",
               "target_ids": ["ad_1", "scope_1"], "value": 40, "unit": "USD"}
        accepted, rejected = validate_allocation_conditions(
            [proposal, cap], self.sources, self.candidate_ids, self.request, (self.limit,))
        self.assertEqual(len(accepted), 2)
        self.assertEqual(rejected, [])

        altered = dict(cap, exact_quote="supports up to $400 of additional spend")
        unknown = dict(proposal, condition_type="creative_clearance", target_ids=["ad_unknown"])
        accepted, rejected = validate_allocation_conditions(
            [altered, unknown], self.sources, self.candidate_ids, self.request, (self.limit,))
        self.assertEqual(accepted, [])
        self.assertEqual({item["reason"] for item in rejected}, {"quote_span_mismatch", "unknown_target_id"})

    def test_validated_conditions_apply_deterministically(self) -> None:
        conditions = [
            {"condition_type": "minimum_confirmed_outcomes", "target_ids": ["ad_1"], "value": 11},
            {"condition_type": "spend_cap_usd", "target_ids": ["ad_1"], "value": 40,
             "source_id": "ad-limit-x"},
            {"condition_type": "hard_stop", "target_ids": ["ad_2"],
             "exact_quote": "Do not fund ad_2.", "source_id": "ad-limit-x"},
        ]
        global_minimum, per_ad = apply_minimum_outcome_conditions(4, conditions)
        self.assertEqual(global_minimum, 4)
        self.assertEqual(per_ad, {"ad_1": 11})
        caps = {("ad_1", "scope_1"): {"cap_usd": 100.0, "ad_cap_usd": 100.0},
                ("ad_2", "scope_1"): {"cap_usd": 100.0, "ad_cap_usd": 100.0}}
        apply_allocation_constraints(caps, conditions)
        self.assertEqual(caps[("ad_1", "scope_1")]["cap_usd"], 40.0)
        self.assertTrue(caps[("ad_2", "scope_1")]["hard_stop"])
        self.assertEqual(caps[("ad_2", "scope_1")]["cap_usd"], 0.0)


if __name__ == "__main__":
    unittest.main()
