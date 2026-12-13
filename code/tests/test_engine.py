from __future__ import annotations

import csv
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "code"))

from data_access import ReadOnlyDataAccess
from main import build_case
from rules import parse_rules


class CampaignEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data = ReadOnlyDataAccess(ROOT / "dataset")
        with (ROOT / "dataset" / "sample_marketing_requests.csv").open(newline="", encoding="utf-8-sig") as stream:
            cls.requests = {row["case_id"]: row for row in csv.DictReader(stream)}

    def test_after_cutoff_records_are_excluded(self) -> None:
        early = self.data.get_deliveries("case_01", "2026-05-26")
        self.assertTrue(all(record.delivery_date <= "2026-05-26" for record in early.client))
        self.assertNotIn("delivery_03", {record.delivery_id for record in early.client})
        outcomes = self.data.get_outcomes("case_01", "2026-05-28", "first_fulfilled_attributed_app_order")
        self.assertNotIn("delivery_03", {record.delivery_id for record in outcomes.client})

    def test_pending_secondary_is_distinct_from_a_measured_zero(self) -> None:
        request = dict(self.requests["case_01"])
        _, pending_trace = build_case(self.data, request)
        pending = next(metric for metric in pending_trace["metrics"]
                       if metric["ad_id"] == "ad_12" and metric["scope_id"] == "scope_29")
        self.assertEqual(pending["secondary_status"], "pending")
        self.assertIsNone(pending["secondary_value"])
        self.assertIsNone(pending["meets_limit"])

        request["as_of"] = "2026-06-08"
        _, settled_trace = build_case(self.data, request)
        settled = next(metric for metric in settled_trace["metrics"]
                       if metric["ad_id"] == "ad_12" and metric["scope_id"] == "scope_29")
        self.assertEqual(settled["secondary_status"], "confirmed")
        self.assertEqual(settled["secondary_value"], 0.0)
        self.assertTrue(settled["meets_limit"])

    def test_case_01_allocation_matches_the_worked_sample(self) -> None:
        row, trace = build_case(self.data, self.requests["case_01"])
        import json
        allocations = json.loads(row["allocations_json"])
        self.assertEqual(allocations, [
            {"ad_variant_id": "ad_13", "scope": {"scope_id": "scope_29"}, "allocation_usd": 110.0},
            {"ad_variant_id": "ad_12", "scope": {"scope_id": "scope_110"}, "allocation_usd": 55.0},
        ])
        self.assertEqual(row["unallocated_budget_usd"], "15.00")
        self.assertEqual(trace["model_calls"], 0)

    def test_request_test_cost_is_parsed_and_guardrail_gte_is_inclusive(self) -> None:
        request = dict(self.requests["case_636"])
        limits = self.data.get_limits(request["case_id"], request["as_of"]).client
        rules = parse_rules(request, limits)
        self.assertEqual(rules.test_terms.media_per_arm_usd, 25.0)
        self.assertEqual(rules.test_terms.total_cost_usd, 50.0)
        second_request = dict(self.requests["case_637"])
        second_limits = self.data.get_limits(second_request["case_id"], second_request["as_of"]).client
        second_rules = parse_rules(second_request, second_limits)
        self.assertEqual(second_rules.test_terms.media_per_arm_usd, 25.0)
        request = self.requests["case_25"]
        self.assertEqual(request["secondary_operator"], ">=")
        _, trace = build_case(self.data, request)
        boundary = next(metric for metric in trace["metrics"]
                        if metric["secondary_value"] == float(request["secondary_limit_pct"]))
        self.assertTrue(boundary["meets_limit"])

    def test_limit_reason_parses_cost_sample_capacity_and_reporting_time(self) -> None:
        limit_set = self.data.get_limits("case_50", "2026-01-27")
        request = {"case_id": "fixture", "as_of": "2026-01-27", "decision_deadline": "2026-01-30",
                   "objective": "cost_per_outcome", "secondary_operator": "<=",
                   "secondary_limit_pct": "10", "question": "Prepare the controlled experiment."}
        rules = parse_rules(request, limit_set.client)
        terms = rules.test_terms
        self.assertEqual(terms.media_per_arm_usd, 22.0)
        self.assertEqual(terms.setup_fee_usd, 6.0)
        self.assertEqual(terms.total_cost_usd, 50.0)
        self.assertEqual(terms.minimum_sample_per_arm, 15)
        self.assertEqual(terms.available_capacity_per_arm, 34)
        self.assertEqual(terms.assignments_per_arm_per_day, 18)
        self.assertEqual(terms.reporting_days, 2)
        self.assertIn("2026-01-28", terms.dates)
        self.assertFalse(rules.errors)


if __name__ == "__main__":
    unittest.main()
