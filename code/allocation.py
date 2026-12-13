"""Greedy objective-ranked allocation subject to all applicable caps."""

from __future__ import annotations

from typing import Any

from metrics import is_guardrail_pass, ranking_key


def allocate(request: dict[str, str], metrics: list[dict[str, Any]],
             caps: dict[tuple[str, str], dict[str, Any]]) -> tuple[list[dict[str, Any]], float, list[dict[str, Any]]]:
    budget = max(0.0, float(request["budget_usd"]))
    objective = request["objective"]
    candidates = []
    for metric in metrics:
        if not is_guardrail_pass(metric):
            continue
        if objective in {"net_value", "max_confirmed_outcomes"} and (metric["value_per_spend"] or 0) <= 0:
            continue
        candidates.append(metric)
    candidates.sort(key=lambda metric: ranking_key(metric, objective))

    scope_remaining: dict[str, float] = {}
    for (_, scope_id), record in caps.items():
        raw = record.get("scope_cap_usd")
        if raw is not None:
            scope_remaining[scope_id] = min(scope_remaining.get(scope_id, float("inf")), max(0.0, float(raw)))

    allocations = []
    remaining = budget
    if request.get("_exclusive_reservation"):
        # A reservation is indivisible: choose one positive, feasible full booking.
        for metric in candidates:
            key = (metric["ad_id"], metric["scope_id"])
            placement = caps.get(key, {})
            reservation = metric.get("reservation_price_usd")
            if reservation is None or reservation <= 0 or reservation > remaining or placement.get("hard_stop"):
                continue
            if placement.get("cap_usd") is not None and reservation > float(placement["cap_usd"]) + 1e-9:
                continue
            if metric["scope_id"] in scope_remaining and reservation > scope_remaining[metric["scope_id"]] + 1e-9:
                continue
            allocations.append({"ad_variant_id": metric["ad_id"], "scope": {"scope_id": metric["scope_id"]},
                                "allocation_usd": round(float(reservation), 2)})
            remaining = round(remaining - float(reservation), 2)
            break
    else:
        for metric in candidates:
            if remaining <= 0:
                break
            key = (metric["ad_id"], metric["scope_id"])
            placement = caps.get(key, {})
            if placement.get("hard_stop"):
                continue
            ad_cap = placement.get("ad_cap_usd")
            placement_cap = placement.get("cap_usd")
            amount = remaining
            if ad_cap is not None:
                amount = min(amount, max(0.0, float(ad_cap)))
            if placement_cap is not None:
                amount = min(amount, max(0.0, float(placement_cap)))
            if metric["scope_id"] in scope_remaining:
                amount = min(amount, scope_remaining[metric["scope_id"]])
            amount = round(amount, 2)
            if amount <= 0:
                continue
            allocations.append({"ad_variant_id": metric["ad_id"], "scope": {"scope_id": metric["scope_id"]},
                                "allocation_usd": amount})
            remaining = round(remaining - amount, 2)
            if metric["scope_id"] in scope_remaining:
                scope_remaining[metric["scope_id"]] = round(scope_remaining[metric["scope_id"]] - amount, 2)

    guardrails = []
    for metric in metrics:
        key = (metric["ad_id"], metric["scope_id"])
        placement = caps.get(key, {})
        guardrails.append({
            "ad_id": metric["ad_id"], "scope_id": metric["scope_id"],
            "primary_available": metric["primary_value"] is not None,
            "secondary_status": metric["secondary_status"],
            "secondary_value_pct": metric["secondary_value"],
            "secondary_limit_pct": metric["secondary_limit"],
            "secondary_operator": metric["secondary_operator"],
            "guardrail": "pass" if metric["meets_limit"] is True else
                         "fail" if metric["meets_limit"] is False else "unknown",
            "eligible_for_funding": is_guardrail_pass(metric) and not placement.get("hard_stop", False),
            "minimum_confirmed_outcomes": metric.get("minimum_confirmed_outcomes"),
            "meets_minimum_confirmed_outcomes": metric.get("meets_minimum_confirmed_outcomes"),
            "cap_usd": placement.get("cap_usd"),
            "limit_sources": placement.get("source_ids", []),
            "hard_stop": placement.get("hard_stop", False),
        })
    return allocations, round(max(0.0, remaining), 2), guardrails
