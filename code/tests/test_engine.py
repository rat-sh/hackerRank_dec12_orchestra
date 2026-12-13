from __future__ import annotations

import csv
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "code"))

from data_access import ReadOnlyDataAccess
from main import _proposed_test, build_case
from metrics import is_guardrail_pass
from rules import _extract_net_value_terms, parse_rules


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

    def test_alternative_capacity_quotes_are_left_unresolved(self) -> None:
        with (ROOT / "dataset" / "marketing_requests.csv").open(newline="", encoding="utf-8-sig") as stream:
            request = next(row for row in csv.DictReader(stream) if row["case_id"] == "case_433")
        limits = self.data.get_limits(request["case_id"], request["as_of"]).client
        rules = parse_rules(request, limits)
        self.assertFalse(rules.errors)
        self.assertIsNone(rules.test_terms.available_capacity_per_arm)
        self.assertTrue(rules.test_terms.warnings)

    def test_conditional_test_request_is_not_emitted_as_unconditional(self) -> None:
        plain = "Recommend a follow-up creative test for a new opening."
        gated = plain + " Only if the current cohort has a settled count of zero."
        self.assertTrue(_proposed_test(plain))
        self.assertFalse(_proposed_test(gated))
        conditions = parse_rules({"case_id": "fixture", "as_of": "2026-01-01",
                                  "objective": "cost_per_outcome", "secondary_operator": "<=",
                                  "secondary_limit_pct": "10", "question": gated}, ()).question_conditions
        self.assertEqual(conditions[0].kind, "conditional")

    def test_net_value_terms_from_question_use_cutoff_and_historical_formula(self) -> None:
        request = next(row for row in self._all_requests() if row["case_id"] == "case_36")
        row, trace = build_case(self.data, request)
        self.assertTrue(trace["allocation_valid"])
        terms = {term["ad_id"]: term for term in trace["parsed_rules"]["net_value_terms"]}
        self.assertEqual(terms["ad_09"]["contribution_usd"], 22.0)
        self.assertEqual(terms["ad_11"]["contribution_usd"], 25.0)
        self.assertEqual(terms["ad_09"]["source_id"], "question")
        self.assertLessEqual(terms["ad_09"]["effective_on"], request["as_of"])
        self.assertTrue(any(item["allocation_usd"] > 0 for item in __import__("json").loads(row["allocations_json"])))

    def test_net_value_terms_from_limit_reason_use_signed_cutoff_record_and_projection(self) -> None:
        request = next(row for row in self._all_requests() if row["case_id"] == "case_59")
        row, trace = build_case(self.data, request)
        self.assertTrue(trace["allocation_valid"])
        terms = {term["ad_id"]: term for term in trace["parsed_rules"]["net_value_terms"]}
        self.assertEqual(terms["ad_101"]["source_id"], "ad-limit_737")
        self.assertEqual(terms["ad_102"]["source_id"], "ad-limit_739")
        self.assertEqual(terms["ad_101"]["reservation_price_usd"], 135.0)
        self.assertEqual(trace["parsed_rules"]["net_value_projection_formula"],
                         "floor(reservation_price_usd * historical_qualifying_outcomes / historical_spend_usd)")
        for term in terms.values():
            self.assertLessEqual(term["effective_on"], request["as_of"])
            self.assertLessEqual(term["reported_on"], request["as_of"])
        chosen = next(metric for metric in trace["metrics"] if metric["ad_id"] == "ad_101"
                      and metric["scope_id"] == terms["ad_101"]["scope_id"])
        self.assertEqual(chosen["projected_qualifying_outcomes"], 21)
        self.assertTrue(any(item["allocation_usd"] > 0 for item in __import__("json").loads(row["allocations_json"])))

    def test_unapproved_next_cycle_and_unreported_terms_are_ignored(self) -> None:
        future_limit = SimpleNamespace(
            fundable=True, effective_on="2026-08-02", reported_on="2026-08-01",
            reason="Signed contribution is $99 per qualifying order for the full $100 booking.",
            ad_id="ad_1", source_id="limit_future", scope_id="scope_1")
        question = ("Signed contribution terms published and effective on 2026-08-02 are $99 for ad_1. "
                    "An unapproved next-cycle revision is $120 per qualifying unit for ad_1.")
        self.assertEqual(_extract_net_value_terms(question, (future_limit,), "2026-08-01"), ())

    def test_minimum_confirmed_outcome_condition_gates_funding(self) -> None:
        request = next(row for row in self._all_requests() if row["case_id"] == "case_74")
        rules = parse_rules(request, self.data.get_limits(request["case_id"], request["as_of"]).client)
        self.assertEqual(rules.minimum_confirmed_outcomes, 11)
        metric = {"fundable": True, "primary_value": 12.0, "meets_limit": True,
                  "meets_minimum_confirmed_outcomes": False}
        self.assertFalse(is_guardrail_pass(metric))
        metric["meets_minimum_confirmed_outcomes"] = True
        self.assertTrue(is_guardrail_pass(metric))

    def test_signed_creative_clearance_is_a_fail_closed_per_placement_gate(self) -> None:
        cases = {row["case_id"]: row for row in self._all_requests()}
        for case_id in ("case_303", "case_93", "case_86"):
            request = cases[case_id]
            _, unclear_trace = build_case(self.data, request)
            requirements = unclear_trace["parsed_rules"]["creative_requirements"]
            self.assertTrue(requirements)
            self.assertTrue(all(item["status"] == "unclear"
                                for assessments in unclear_trace["creative_clearance"].values()
                                for item in assessments))
            self.assertEqual(unclear_trace["allocations"], [])
            self.assertTrue(all(unclear_trace["placement_caps"][f"{item['ad_id']}|{item['scope_id']}"]["hard_stop"]
                                for item in requirements))
        request = cases["case_86"]
        rules = parse_rules(request, self.data.get_limits("case_86", request["as_of"]).client)
        self.assertEqual({item.source_id for item in rules.creative_requirements}, {"ad-limit_867", "ad-limit_868"})
        compliant = {}
        for requirement in rules.creative_requirements:
            compliant.setdefault(f"{requirement.ad_id}|{requirement.scope_id}", []).append({
                "source_id": requirement.source_id, "requirement_quote": requirement.exact_quote,
                "status": "complies", "media_source_id": requirement.ad_id,
                "evidence": [{"locator": "frame at 00:00", "observation": "required rider and bar are visible"}],
            })
        row, trace = build_case(self.data, request, creative_clearance=compliant)
        self.assertTrue(trace["allocations"])
        self.assertIn(trace["allocations"][0]["ad_variant_id"], {"ad_208", "ad_209"})
        self.assertEqual(trace["allocations"][0]["scope"]["scope_id"], "scope_1106")

    def test_creative_clearance_ignores_future_and_superseded_requirements(self) -> None:
        request = {"case_id": "fixture", "as_of": "2026-01-10", "objective": "cost_per_outcome",
                   "secondary_operator": "<=", "secondary_limit_pct": "10", "question": "Review the booking."}
        future = SimpleNamespace(source_id="limit_future", ad_id="ad_1", scope_id="scope_1", fundable=True,
                                 max_spend_usd=None, remaining_capacity=None,
                                 effective_on="2026-01-11", reported_on="2026-01-10",
                                 reason="Signed requirement: the opening frame must show the green package.")
        superseded = SimpleNamespace(source_id="limit_old", ad_id="ad_2", scope_id="scope_2", fundable=True,
                                     max_spend_usd=None, remaining_capacity=None,
                                     effective_on="2026-01-08", reported_on="2026-01-08",
                                     reason="Preliminary requirement superseded by signed handoff: show the green package.")
        self.assertEqual(parse_rules(request, (future, superseded)).creative_requirements, ())

    @staticmethod
    def _all_requests():
        with (ROOT / "dataset" / "marketing_requests.csv").open(newline="", encoding="utf-8-sig") as stream:
            return list(csv.DictReader(stream))


if __name__ == "__main__":
    unittest.main()
