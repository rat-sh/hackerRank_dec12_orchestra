"""Exact-source validation and deterministic application contract for LLM conditions."""

from __future__ import annotations

import re
from typing import Any


_MINIMUM = re.compile(r"\bat least\s+(\d+)\s+confirmed outcomes?\s+before funding\b", re.I)
_SPEND_CAP = re.compile(r"\b(?:up to|no more than|maximum(?: of)?|cap(?:ped)? at)\s+\$\s*([\d,]+(?:\.\d{1,2})?)", re.I)
_HARD_STOP = re.compile(r"\b(?:do not fund|must not fund|cannot fund|no remaining (?:budget|inventory|capacity)|closed to funding|ineligible)\b", re.I)
_MEDIA = re.compile(r"\b(?:image|visual|creative|shot|frame|footage|video|render|card|gallery|tile|screen|device|presenter|dialog|pack)\b", re.I)


def validate_allocation_conditions(proposals: list[dict[str, Any]], sources: list[dict[str, str]],
                                   candidate_ids: set[str], request: dict[str, str],
                                   limits: tuple[Any, ...]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Accept only exact source spans and narrowly typed conditions with deterministic semantics."""
    source_text = {item["source_id"]: item["text"] for item in sources}
    limit_by_source = {item.source_id: item for item in limits}
    from rules import current_limit_records
    latest_limit_ids = {item.source_id for item in current_limit_records(limits, request.get("as_of", ""))}
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    cutoff = request.get("as_of", "")
    for index, proposal in enumerate(proposals):
        reason = None
        sid = proposal.get("source_id")
        text = source_text.get(sid)
        quote = proposal.get("exact_quote")
        start, end = proposal.get("start"), proposal.get("end")
        kind = proposal.get("condition_type")
        targets = proposal.get("target_ids") or []
        value = proposal.get("value")
        unit = proposal.get("unit")
        if text is None:
            reason = "unknown_source"
        elif not isinstance(start, int) or not isinstance(end, int) or start < 0 or end <= start or end > len(text):
            reason = "invalid_quote_offsets"
        elif text[start:end] != quote:
            reason = "quote_span_mismatch"
        elif not isinstance(targets, list) or not set(targets).issubset(candidate_ids):
            reason = "unknown_target_id"
        elif not targets and kind != "minimum_confirmed_outcomes":
            reason = "missing_target_id"
        elif kind == "minimum_confirmed_outcomes":
            match = _MINIMUM.search(quote or "")
            if not match or unit != "outcomes" or value is None or int(value) != int(match.group(1)):
                reason = "minimum_outcome_schema_mismatch"
            elif any(not target.startswith("ad_") for target in targets):
                reason = "minimum_outcome_target_must_be_ad_id"
            elif sid != "question":
                record = limit_by_source.get(sid)
                if (record is None or sid not in latest_limit_ids or "signed" not in (record.reason or "").casefold()
                        or re.search(r"\b(?:preliminary|superseded|unapproved|draft|proposed)\b",
                                     record.reason or "", re.I)
                        or record.effective_on > cutoff or record.reported_on > cutoff):
                    reason = "minimum_outcome_source_not_cutoff_safe"
                elif record.ad_id not in targets:
                    reason = "minimum_outcome_target_not_bound_to_limit_source"
        elif kind in {"spend_cap_usd", "hard_stop", "creative_clearance"}:
            record = limit_by_source.get(sid)
            if sid != "question" and (record is None or sid not in latest_limit_ids
                    or "signed" not in (record.reason or "").casefold()
                    or re.search(r"\b(?:preliminary|superseded|unapproved|draft|proposed)\b",
                                 record.reason or "", re.I)
                    or record.effective_on > cutoff or record.reported_on > cutoff):
                reason = "condition_requires_signed_cutoff_safe_limit"
            elif sid != "question" and record is not None and record.ad_id not in targets and record.scope_id not in targets:
                reason = "target_does_not_match_limit_source"
            elif sid != "question" and record is not None and kind in {"spend_cap_usd", "hard_stop"} and (
                    record.ad_id not in targets or record.scope_id not in targets):
                reason = "signed_limit_target_must_include_ad_and_scope"
            elif sid != "question" and record is not None and kind == "hard_stop" and not set(targets).issubset({record.ad_id, record.scope_id}):
                reason = "hard_stop_target_not_bound_to_limit_source"
            elif kind == "spend_cap_usd":
                match = _SPEND_CAP.search(quote or "")
                if not match or unit != "USD" or value is None or abs(float(value) - float(match.group(1).replace(",", ""))) > 0.005:
                    reason = "spend_cap_schema_mismatch"
            elif kind == "hard_stop":
                if not _HARD_STOP.search(quote or "") or _MEDIA.search(quote or ""):
                    reason = "hard_stop_not_unconditional_or_is_media_condition"
                elif value is not None or unit is not None:
                    reason = "hard_stop_has_unexpected_value"
            else:
                if (sid == "question" or not _MEDIA.search(quote or "")
                        or value is not None or unit not in (None, "creative")
                        or record.ad_id not in targets or record.scope_id not in targets):
                    reason = "creative_clearance_schema_mismatch"
        else:
            reason = "condition_type_not_allowlisted"

        if reason:
            rejected.append({"index": index, "source_id": sid, "reason": reason})
        else:
            accepted.append({"source_id": sid, "exact_quote": quote, "start": start, "end": end,
                             "condition_type": kind, "target_ids": targets, "value": value,
                             "unit": unit,
                             "bound_ad_id": limit_by_source[sid].ad_id if sid in limit_by_source else None,
                             "bound_scope_id": limit_by_source[sid].scope_id if sid in limit_by_source else None,
                             "effective_on": limit_by_source[sid].effective_on if sid in limit_by_source else cutoff,
                             "reported_on": limit_by_source[sid].reported_on if sid in limit_by_source else cutoff})
    return accepted, rejected


def apply_minimum_outcome_conditions(parsed_minimum: int | None,
                                    conditions: list[dict[str, Any]]) -> tuple[int | None, dict[str, int]]:
    thresholds = [parsed_minimum] if parsed_minimum is not None else []
    by_ad: dict[str, int] = {}
    for item in conditions:
        if item["condition_type"] != "minimum_confirmed_outcomes":
            continue
        if item["target_ids"]:
            for ad_id in item["target_ids"]:
                by_ad[ad_id] = max(by_ad.get(ad_id, 0), int(item["value"]))
        else:
            thresholds.append(int(item["value"]))
    return (max(thresholds) if thresholds else None), by_ad


def apply_allocation_constraints(caps: dict[tuple[str, str], dict[str, Any]],
                                 conditions: list[dict[str, Any]]) -> None:
    """Apply only validated allowlisted cap and stop conditions to deterministic caps."""
    for condition in conditions:
        targets = set(condition["target_ids"])
        if condition["condition_type"] not in {"spend_cap_usd", "hard_stop"}:
            continue
        for (ad_id, scope_id), placement in caps.items():
            bound_ad, bound_scope = condition.get("bound_ad_id"), condition.get("bound_scope_id")
            if bound_ad and bound_scope:
                if (ad_id, scope_id) != (bound_ad, bound_scope):
                    continue
            elif ad_id not in targets and scope_id not in targets:
                continue
            if condition["condition_type"] == "spend_cap_usd":
                limit = float(condition["value"])
                current = placement.get("cap_usd")
                placement["cap_usd"] = min(limit, float(current)) if current is not None else limit
                current_ad = placement.get("ad_cap_usd")
                placement["ad_cap_usd"] = min(limit, float(current_ad)) if current_ad is not None else limit
                placement.setdefault("source_ids", []).append(condition["source_id"])
            else:
                placement["hard_stop"] = True
                placement["cap_usd"] = 0.0
                placement.setdefault("prohibitions", []).append(condition["exact_quote"])
