"""Typed, read-only access to the December campaign evidence.

This module retrieves records and resolves report snapshots; it does not make
allocation decisions. Every returned database record carries its source ID.
Peer evidence is kept in a separate ``EvidenceSet.peers`` collection and is
never marked fundable.
"""

from __future__ import annotations

from dataclasses import dataclass
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Generic, Iterator, TypeVar
import re
import sqlite3


T = TypeVar("T")


@dataclass(frozen=True)
class EvidenceSet(Generic[T]):
    client: tuple[T, ...]
    peers: tuple[T, ...]


@dataclass(frozen=True)
class BriefRecord:
    source_id: str
    campaign_id: str
    text: str
    temporal_basis: str


@dataclass(frozen=True)
class ScopeRecord:
    source_id: str
    scope_id: str
    case_id: str | None
    country: str
    region: str | None
    audience: str
    platform: str
    channel: str
    device: str | None
    os: str | None
    language: str | None
    age_band: str | None
    eligible: bool | None
    max_spend_usd: float | None
    is_peer: bool
    fundable: bool


@dataclass(frozen=True)
class DeliveryRecord:
    source_id: str
    delivery_id: str
    scope_id: str
    case_id: str | None
    ad_id: str
    ad_source: str
    delivery_date: str
    impressions: int
    clicks: int
    interactions: int | None
    video_starts: int | None
    spend_usd: float
    is_peer: bool
    fundable: bool


@dataclass(frozen=True)
class OutcomeRecord:
    source_id: str
    source_ids_considered: tuple[str, ...]
    delivery_id: str
    scope_id: str
    ad_id: str
    event: str
    stage: str
    count: int | None
    reported_on: str
    settles_on: str | None
    measurement_definition: str | None
    resolution: str
    is_pending: bool
    is_peer: bool
    fundable: bool


@dataclass(frozen=True)
class SecondaryRecord:
    source_id: str
    source_ids_considered: tuple[str, ...]
    delivery_id: str
    scope_id: str
    ad_id: str
    metric: str
    numerator: int | None
    denominator: int | None
    window_days: int
    reported_on: str
    settles_on: str | None
    is_pending: bool
    is_peer: bool
    fundable: bool


@dataclass(frozen=True)
class LimitRecord:
    source_id: str
    scope_id: str
    ad_id: str
    max_spend_usd: float | None
    remaining_capacity: int | None
    effective_on: str
    reported_on: str
    reason: str
    is_peer: bool
    fundable: bool


@dataclass(frozen=True)
class ABTestRecord:
    source_id: str
    comparison_id: str
    arm_id: str
    delivery_id: str
    assignment_method: str
    changed_element: str
    held_fixed: str
    reported_on: str
    scope_id: str
    ad_id: str
    is_peer: bool
    fundable: bool


@dataclass(frozen=True)
class VideoSegmentRecord:
    source_id: str
    delivery_id: str
    scope_id: str
    ad_id: str
    segment_start_ms: int
    segment_end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: int | None
    reported_on: str
    is_peer: bool
    fundable: bool


@dataclass(frozen=True)
class CreativeRecord:
    source_id: str
    ad_id: str
    campaign_id: str
    ad_copy: str | None
    cta: str | None
    media_path: str
    ad_source: str
    brand: str
    is_peer: bool


@dataclass(frozen=True)
class _DeliveryContext:
    delivery_id: str
    scope_id: str
    case_id: str | None
    ad_id: str
    ad_source: str
    is_peer: bool
    fundable: bool


class ReadOnlyDataAccess:
    """Read challenge inputs without opening a SQLite database for writes."""

    _DATABASES = {
        "scopes": "case_scopes.sqlite",
        "deliveries": "delivery_report.sqlite",
        "ads": "ads.sqlite",
        "outcomes": "outcome_reports.sqlite",
        "secondary": "secondary_reports.sqlite",
        "limits": "ad_limits.sqlite",
        "ab_tests": "ab_tests.sqlite",
        "video": "video_segment_metrics.sqlite",
    }
    _ATTACHMENTS = {
        "case_scopes": "case_scopes.sqlite",
        "delivery_report": "delivery_report.sqlite",
        "ads": "ads.sqlite",
        "outcome_reports": "outcome_reports.sqlite",
        "secondary_reports": "secondary_reports.sqlite",
        "ad_limits": "ad_limits.sqlite",
        "ab_tests": "ab_tests.sqlite",
        "video_segment_metrics": "video_segment_metrics.sqlite",
    }

    def __init__(self, dataset_dir: str | Path):
        self.dataset_dir = Path(dataset_dir).resolve()

    def _connect(self, database: str) -> sqlite3.Connection:
        path = self.dataset_dir / self._DATABASES[database]
        uri = path.as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True)
        connection.row_factory = sqlite3.Row
        for alias, filename in self._ATTACHMENTS.items():
            if self.dataset_dir / filename == path:
                continue
            attached = (self.dataset_dir / filename).as_uri() + "?mode=ro"
            connection.execute(f"ATTACH DATABASE ? AS {alias}", (attached,))
        connection.execute("PRAGMA query_only = ON")
        return connection

    @contextmanager
    def _read(self, database: str) -> Iterator[sqlite3.Connection]:
        connection = self._connect(database)
        try:
            yield connection
        finally:
            connection.close()

    @staticmethod
    def _cutoff(as_of: str) -> str:
        """Validate ISO calendar dates before using lexical date comparisons."""
        try:
            date.fromisoformat(as_of)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"as_of must be an ISO date (YYYY-MM-DD): {as_of!r}") from exc
        return as_of

    def get_brief(self, campaign_id: str) -> BriefRecord | None:
        """Return a supplied brief. Brief files have no structured publication date."""
        briefs_dir = self.dataset_dir / "campaign_briefs"
        pattern = re.compile(r"Campaign ID\**\s+`([^`]+)`")
        for path in sorted(briefs_dir.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            match = pattern.search(text)
            if match and match.group(1) == campaign_id:
                return BriefRecord(
                    source_id=campaign_id,
                    campaign_id=campaign_id,
                    text=text,
                    temporal_basis="Static supplied brief; no reported_on/effective_on metadata is present.",
                )
        return None

    @staticmethod
    def _scope_record(row: sqlite3.Row, *, peer: bool) -> ScopeRecord:
        eligible = None if row["eligible"] is None else bool(row["eligible"])
        return ScopeRecord(
            source_id=row["scope_id"], scope_id=row["scope_id"], case_id=row["case_id"],
            country=row["country"], region=row["region"], audience=row["audience"],
            platform=row["platform"], channel=row["channel"], device=row["device"],
            os=row["os"], language=row["language"], age_band=row["age_band"],
            eligible=eligible, max_spend_usd=row["max_spend_usd"], is_peer=peer,
            fundable=(not peer and eligible is True),
        )

    def get_scopes(self, case_id: str, as_of: str) -> EvidenceSet[ScopeRecord]:
        """Return case scopes and separately partition comparable peer scopes.

        Peer scopes are selected only when they have peer ads and overlap a
        client scope's country, region, platform, and channel.
        """
        cutoff = self._cutoff(as_of)
        with self._read("scopes") as con:
            client_rows = con.execute(
                "SELECT * FROM case_scopes WHERE case_id = ? ORDER BY scope_id", (case_id,)
            ).fetchall()
            if not client_rows:
                return EvidenceSet((), ())
            peer_rows = con.execute(
                """SELECT DISTINCT s.*
                   FROM case_scopes AS s
                   JOIN delivery_report.delivery_report AS d ON d.scope_id = s.scope_id
                   JOIN ads.ads AS a ON a.ad_id = d.ad_id
                   WHERE s.case_id IS NULL AND a.ad_source = 'peer' AND d.delivery_date <= ?
                     AND EXISTS (
                       SELECT 1 FROM case_scopes AS c
                       WHERE c.case_id = ? AND c.country = s.country
                         AND COALESCE(c.region, '') = COALESCE(s.region, '')
                         AND c.platform = s.platform AND c.channel = s.channel
                     )
                   ORDER BY s.scope_id""",
                (cutoff, case_id),
            ).fetchall()
        return EvidenceSet(
            client=tuple(self._scope_record(row, peer=False) for row in client_rows),
            peers=tuple(self._scope_record(row, peer=True) for row in peer_rows),
        )

    def _delivery_context(self, case_id: str, as_of: str) -> tuple[_DeliveryContext, ...]:
        cutoff = self._cutoff(as_of)
        scopes = self.get_scopes(case_id, cutoff)
        allowed = {s.scope_id: s.is_peer for s in (*scopes.client, *scopes.peers)}
        if not allowed:
            return ()
        marks = ",".join("?" for _ in allowed)
        with self._read("deliveries") as con:
            rows = con.execute(
                f"""SELECT d.delivery_id,d.scope_id,d.ad_id,s.case_id,a.ad_source
                    FROM delivery_report AS d
                    JOIN case_scopes.case_scopes AS s ON s.scope_id=d.scope_id
                    JOIN ads.ads AS a ON a.ad_id=d.ad_id
                    WHERE d.scope_id IN ({marks}) AND d.delivery_date <= ?
                    ORDER BY d.delivery_date,d.delivery_id""",
                (*allowed.keys(), cutoff),
            ).fetchall()
        result = []
        for row in rows:
            peer = allowed[row["scope_id"]] or row["ad_source"] == "peer"
            # A peer creative delivered to a client scope remains peer evidence.
            scope = next((s for s in (*scopes.client, *scopes.peers) if s.scope_id == row["scope_id"]), None)
            fundable = bool(
                not peer and scope is not None and scope.eligible is True
                and row["ad_source"] == "campaign"
            )
            result.append(_DeliveryContext(
                delivery_id=row["delivery_id"], scope_id=row["scope_id"],
                case_id=row["case_id"], ad_id=row["ad_id"], ad_source=row["ad_source"],
                is_peer=peer, fundable=fundable,
            ))
        return tuple(result)

    def get_deliveries(self, case_id: str, as_of: str) -> EvidenceSet[DeliveryRecord]:
        cutoff = self._cutoff(as_of)
        contexts = self._delivery_context(case_id, cutoff)
        if not contexts:
            return EvidenceSet((), ())
        ids = {x.delivery_id for x in contexts}
        marks = ",".join("?" for _ in ids)
        with self._read("deliveries") as con:
            rows = con.execute(
                f"SELECT * FROM delivery_report WHERE delivery_id IN ({marks}) ORDER BY delivery_date,delivery_id",
                tuple(ids),
            ).fetchall()
        context_by_id = {x.delivery_id: x for x in contexts}
        client, peers = [], []
        for row in rows:
            ctx = context_by_id[row["delivery_id"]]
            record = DeliveryRecord(
                source_id=row["delivery_id"], delivery_id=row["delivery_id"],
                scope_id=row["scope_id"], case_id=ctx.case_id, ad_id=row["ad_id"],
                ad_source=ctx.ad_source, delivery_date=row["delivery_date"],
                impressions=row["impressions"], clicks=row["clicks"],
                interactions=row["interactions"], video_starts=row["video_starts"],
                spend_usd=row["spend_usd"], is_peer=ctx.is_peer, fundable=ctx.fundable,
            )
            (peers if ctx.is_peer else client).append(record)
        return EvidenceSet(tuple(client), tuple(peers))

    @staticmethod
    def _definition_priority(definition: str | None) -> tuple[int, str]:
        """Rank known report semantics, then use dates within that semantic class.

        Unknown definitions are retained as ordinary snapshots. Dashboard exports
        are lower priority than qualifying-outcome reconciliations. This is a
        deterministic data-layer rule, not a claim that all future wording is known.
        """
        text = (definition or "").casefold()
        dashboard = any(term in text for term in (
            "operational dashboard", "dashboard placeholder", "rolling ",
        ))
        if dashboard:
            return (0, text)
        final = any(term in text for term in (
            "signed review replacing", "signed seven-day reconciliation",
            "final unique qualifying", "final attributed outcome",
            "final outcome after reconciliation",
        ))
        if final:
            return (3, text)
        if "qualification review still open" in text:
            return (2, text)
        return (1, text)

    def get_outcomes(
        self, case_id: str, as_of: str, event: str | None = None
    ) -> EvidenceSet[OutcomeRecord]:
        cutoff = self._cutoff(as_of)
        contexts = self._delivery_context(case_id, cutoff)
        if not contexts:
            return EvidenceSet((), ())
        by_id = {x.delivery_id: x for x in contexts}
        ids = tuple(by_id)
        marks = ",".join("?" for _ in ids)
        event_sql = " AND r.event = ?" if event is not None else ""
        params: tuple[object, ...] = (*ids, cutoff)
        if event is not None:
            params += (event,)
        with self._read("outcomes") as con:
            rows = con.execute(
                f"""SELECT r.* FROM outcome_reports AS r
                    WHERE r.delivery_id IN ({marks}) AND r.reported_on <= ? {event_sql}
                    ORDER BY r.delivery_id,r.event,r.reported_on,r.report_id""",
                params,
            ).fetchall()
        groups: dict[tuple[str, str, str], list[sqlite3.Row]] = {}
        for row in rows:
            groups.setdefault((row["delivery_id"], row["event"], row["stage"]), []).append(row)
        client, peers = [], []
        for key, history in groups.items():
            winner = max(
                history,
                key=lambda r: (self._definition_priority(r["measurement_definition"])[0],
                               r["reported_on"], r["report_id"]),
            )
            ctx = by_id[key[0]]
            record = OutcomeRecord(
                source_id=winner["report_id"],
                source_ids_considered=tuple(r["report_id"] for r in history),
                delivery_id=winner["delivery_id"], scope_id=ctx.scope_id, ad_id=ctx.ad_id,
                event=winner["event"], stage=winner["stage"], count=winner["count"],
                reported_on=winner["reported_on"], settles_on=winner["settles_on"],
                measurement_definition=winner["measurement_definition"],
                resolution="latest eligible snapshot within the highest-priority measurement definition",
                is_pending=winner["count"] is None, is_peer=ctx.is_peer, fundable=ctx.fundable,
            )
            (peers if ctx.is_peer else client).append(record)
        return EvidenceSet(tuple(client), tuple(peers))

    def get_secondary(
        self, case_id: str, as_of: str, metric: str | None = None
    ) -> EvidenceSet[SecondaryRecord]:
        cutoff = self._cutoff(as_of)
        contexts = self._delivery_context(case_id, cutoff)
        if not contexts:
            return EvidenceSet((), ())
        by_id = {x.delivery_id: x for x in contexts}
        ids = tuple(by_id)
        marks = ",".join("?" for _ in ids)
        metric_sql = " AND r.metric = ?" if metric is not None else ""
        params: tuple[object, ...] = (*ids, cutoff)
        if metric is not None:
            params += (metric,)
        with self._read("secondary") as con:
            rows = con.execute(
                f"""SELECT r.* FROM secondary_reports AS r
                    WHERE r.delivery_id IN ({marks}) AND r.reported_on <= ? {metric_sql}
                    ORDER BY r.delivery_id,r.metric,r.window_days,r.reported_on,r.report_id""",
                params,
            ).fetchall()
        groups: dict[tuple[str, str, int], list[sqlite3.Row]] = {}
        for row in rows:
            groups.setdefault((row["delivery_id"], row["metric"], row["window_days"]), []).append(row)
        client, peers = [], []
        for key, history in groups.items():
            winner = max(history, key=lambda r: (r["reported_on"], r["report_id"]))
            ctx = by_id[key[0]]
            record = SecondaryRecord(
                source_id=winner["report_id"],
                source_ids_considered=tuple(r["report_id"] for r in history),
                delivery_id=winner["delivery_id"], scope_id=ctx.scope_id, ad_id=ctx.ad_id,
                metric=winner["metric"], numerator=winner["numerator"],
                denominator=winner["denominator"], window_days=winner["window_days"],
                reported_on=winner["reported_on"], settles_on=winner["settles_on"],
                is_pending=winner["numerator"] is None, is_peer=ctx.is_peer, fundable=ctx.fundable,
            )
            (peers if ctx.is_peer else client).append(record)
        return EvidenceSet(tuple(client), tuple(peers))

    def get_limits(self, case_id: str, as_of: str) -> EvidenceSet[LimitRecord]:
        cutoff = self._cutoff(as_of)
        scopes = self.get_scopes(case_id, cutoff)
        all_scopes = {s.scope_id: s for s in (*scopes.client, *scopes.peers)}
        if not all_scopes:
            return EvidenceSet((), ())
        marks = ",".join("?" for _ in all_scopes)
        with self._read("limits") as con:
            rows = con.execute(
                f"""SELECT l.*,a.ad_source FROM ad_limits AS l
                    JOIN ads.ads AS a ON a.ad_id=l.ad_id
                    WHERE l.scope_id IN ({marks})
                      AND l.effective_on <= ? AND l.reported_on <= ?
                    ORDER BY l.scope_id,l.ad_id,l.effective_on,l.reported_on,l.limit_id""",
                (*all_scopes, cutoff, cutoff),
            ).fetchall()
        client, peers = [], []
        for row in rows:
            scope = all_scopes[row["scope_id"]]
            peer = scope.is_peer or row["ad_source"] == "peer"
            record = LimitRecord(
                source_id=row["limit_id"], scope_id=row["scope_id"], ad_id=row["ad_id"],
                max_spend_usd=row["max_spend_usd"], remaining_capacity=row["remaining_capacity"],
                effective_on=row["effective_on"], reported_on=row["reported_on"],
                reason=row["reason"], is_peer=peer,
                fundable=(scope.fundable and not peer),
            )
            (peers if peer else client).append(record)
        return EvidenceSet(tuple(client), tuple(peers))

    def get_ab_tests(self, case_id: str, as_of: str) -> EvidenceSet[ABTestRecord]:
        cutoff = self._cutoff(as_of)
        contexts = self._delivery_context(case_id, cutoff)
        if not contexts:
            return EvidenceSet((), ())
        by_id = {x.delivery_id: x for x in contexts}
        ids = tuple(by_id)
        marks = ",".join("?" for _ in ids)
        with self._read("ab_tests") as con:
            rows = con.execute(
                f"""SELECT * FROM ab_tests WHERE delivery_id IN ({marks}) AND reported_on <= ?
                    ORDER BY comparison_id,arm_id,delivery_id""",
                (*ids, cutoff),
            ).fetchall()
        client, peers = [], []
        for row in rows:
            ctx = by_id[row["delivery_id"]]
            record = ABTestRecord(
                source_id=f"{row['comparison_id']}:{row['arm_id']}:{row['delivery_id']}",
                comparison_id=row["comparison_id"], arm_id=row["arm_id"],
                delivery_id=row["delivery_id"], assignment_method=row["assignment_method"],
                changed_element=row["changed_element"], held_fixed=row["held_fixed"],
                reported_on=row["reported_on"], scope_id=ctx.scope_id, ad_id=ctx.ad_id,
                is_peer=ctx.is_peer, fundable=ctx.fundable,
            )
            (peers if ctx.is_peer else client).append(record)
        return EvidenceSet(tuple(client), tuple(peers))

    def get_video_segments(self, case_id: str, as_of: str) -> EvidenceSet[VideoSegmentRecord]:
        cutoff = self._cutoff(as_of)
        contexts = self._delivery_context(case_id, cutoff)
        if not contexts:
            return EvidenceSet((), ())
        by_id = {x.delivery_id: x for x in contexts}
        ids = tuple(by_id)
        marks = ",".join("?" for _ in ids)
        with self._read("video") as con:
            rows = con.execute(
                f"""SELECT * FROM video_segment_metrics WHERE delivery_id IN ({marks})
                    AND reported_on <= ? ORDER BY delivery_id,segment_start_ms,segment_end_ms""",
                (*ids, cutoff),
            ).fetchall()
        client, peers = [], []
        for row in rows:
            ctx = by_id[row["delivery_id"]]
            record = VideoSegmentRecord(
                source_id=row["segment_report_id"], delivery_id=row["delivery_id"],
                scope_id=ctx.scope_id, ad_id=ctx.ad_id,
                segment_start_ms=row["segment_start_ms"], segment_end_ms=row["segment_end_ms"],
                playbacks_at_start=row["playbacks_at_start"], playbacks_at_end=row["playbacks_at_end"],
                cta_clicks=row["cta_clicks"], reported_on=row["reported_on"],
                is_peer=ctx.is_peer, fundable=ctx.fundable,
            )
            (peers if ctx.is_peer else client).append(record)
        return EvidenceSet(tuple(client), tuple(peers))

    def get_creative(self, ad_id: str) -> CreativeRecord | None:
        with self._read("ads") as con:
            row = con.execute("SELECT * FROM ads WHERE ad_id = ?", (ad_id,)).fetchone()
        if row is None:
            return None
        peer = row["ad_source"] == "peer"
        return CreativeRecord(
            source_id=row["ad_id"], ad_id=row["ad_id"], campaign_id=row["campaign_id"],
            ad_copy=row["ad_copy"], cta=row["cta"], media_path=row["media_path"],
            ad_source=row["ad_source"], brand=row["brand"], is_peer=peer,
        )
