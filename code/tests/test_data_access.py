from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from data_access import ReadOnlyDataAccess


DATASET = Path(__file__).resolve().parents[2] / "dataset"


class ReadOnlyDataAccessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data = ReadOnlyDataAccess(DATASET)

    def test_reported_and_effective_dates_do_not_leak(self) -> None:
        # The Seattle text secondary report is not visible until June 5.
        before = self.data.get_secondary("case_01", "2026-06-04", "seven_day_uninstall_rate")
        self.assertNotIn("secondary-report_04", {r.source_id for r in before.client})
        on_cutoff = self.data.get_secondary("case_01", "2026-06-05", "seven_day_uninstall_rate")
        self.assertIn("secondary-report_04", {r.source_id for r in on_cutoff.client})

        # Jan 28 limit is both effective and reported after case_50's Jan 27 cutoff.
        limits = self.data.get_limits("case_50", "2026-01-27")
        ids = {r.source_id for r in limits.client}
        self.assertIn("ad-limit_10", ids)
        self.assertNotIn("ad-limit_11", ids)

        # A delivery after the cutoff is not part of the historical evidence.
        early = self.data.get_deliveries("case_01", "2026-05-26")
        self.assertTrue(all(r.delivery_date <= "2026-05-26" for r in early.client))

    def test_outcome_revisions_use_definition_and_do_not_sum(self) -> None:
        outcomes = self.data.get_outcomes(
            "case_323", "2026-01-30", event="confirmed_eligible_kit_request"
        )
        selected = next(r for r in outcomes.client if r.delivery_id == "delivery_1061")
        # The signed reconciliation supersedes the cumulative snapshot; a later
        # operational dashboard export is not a qualifying-outcome revision.
        self.assertEqual(selected.source_id, "outcome-report_2200")
        self.assertEqual(selected.count, 13)
        self.assertEqual(
            set(selected.source_ids_considered),
            {"outcome-report_2197", "outcome-report_2200", "outcome-report_5211"},
        )

        # At the earlier cutoff the later signed reconciliation is not visible.
        earlier = self.data.get_outcomes(
            "case_323", "2026-01-27", event="confirmed_eligible_kit_request"
        )
        earlier_selected = next(r for r in earlier.client if r.delivery_id == "delivery_1061")
        self.assertEqual(earlier_selected.source_id, "outcome-report_2197")
        self.assertEqual(earlier_selected.count, 23)

    def test_null_is_pending_and_distinct_from_zero(self) -> None:
        pending = self.data.get_secondary("case_01", "2026-06-05", "seven_day_uninstall_rate")
        seattle_text = next(r for r in pending.client if r.delivery_id == "delivery_04")
        self.assertIsNone(seattle_text.numerator)
        self.assertTrue(seattle_text.is_pending)

        settled = self.data.get_secondary("case_01", "2026-06-08", "seven_day_uninstall_rate")
        seattle_text_settled = next(r for r in settled.client if r.delivery_id == "delivery_04")
        self.assertEqual(seattle_text_settled.numerator, 0)
        self.assertFalse(seattle_text_settled.is_pending)

    def test_ineligible_and_peer_records_are_never_fundable(self) -> None:
        scopes = self.data.get_scopes("case_10", "2026-12-13")
        ineligible = [s for s in scopes.client if s.eligible is False]
        self.assertTrue(ineligible)
        self.assertTrue(all(not s.fundable for s in ineligible))

        peer_scopes = self.data.get_scopes("case_01", "2026-06-05").peers
        self.assertTrue(peer_scopes)
        self.assertTrue(all(s.is_peer and not s.fundable for s in peer_scopes))
        peer_deliveries = self.data.get_deliveries("case_01", "2026-06-05").peers
        self.assertTrue(peer_deliveries)
        self.assertTrue(all(r.is_peer and not r.fundable for r in peer_deliveries))

    def test_creative_and_brief_include_lineage(self) -> None:
        creative = self.data.get_creative("ad_13")
        brief = self.data.get_brief("campaign_03")
        self.assertIsNotNone(creative)
        self.assertEqual(creative.source_id, "ad_13")
        self.assertIsNotNone(brief)
        self.assertEqual(brief.source_id, "campaign_03")
        self.assertIn("no reported_on/effective_on metadata", brief.temporal_basis)

    def test_all_tool_records_have_source_ids_and_cutoff_dates(self) -> None:
        cutoff = "2026-06-05"
        scopes = self.data.get_scopes("case_01", cutoff)
        deliveries = self.data.get_deliveries("case_01", cutoff)
        outcomes = self.data.get_outcomes("case_01", cutoff)
        secondary = self.data.get_secondary("case_01", cutoff)
        limits = self.data.get_limits("case_01", cutoff)
        comparisons = self.data.get_ab_tests("case_01", cutoff)
        segments = self.data.get_video_segments("case_01", cutoff)
        records = [
            *scopes.client, *scopes.peers, *deliveries.client, *deliveries.peers,
            *outcomes.client, *outcomes.peers, *secondary.client, *secondary.peers,
            *limits.client, *limits.peers, *comparisons.client, *comparisons.peers,
            *segments.client, *segments.peers,
        ]
        self.assertTrue(records)
        self.assertTrue(all(r.source_id for r in records))
        self.assertTrue(all(r.delivery_date <= cutoff for r in (*deliveries.client, *deliveries.peers)))
        self.assertTrue(all(r.reported_on <= cutoff for r in (*outcomes.client, *outcomes.peers)))
        self.assertTrue(all(r.reported_on <= cutoff for r in (*secondary.client, *secondary.peers)))
        self.assertTrue(all(r.effective_on <= cutoff and r.reported_on <= cutoff
                            for r in (*limits.client, *limits.peers)))
        self.assertTrue(all(r.reported_on <= cutoff for r in (*comparisons.client, *comparisons.peers)))
        self.assertTrue(all(r.reported_on <= cutoff for r in (*segments.client, *segments.peers)))


if __name__ == "__main__":
    unittest.main()
