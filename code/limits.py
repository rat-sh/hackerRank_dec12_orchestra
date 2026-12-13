"""Resolve scope, ad-spend, and remaining-capacity constraints as of cutoff."""

from __future__ import annotations

from typing import Any

from rules import ParsedRules


def placement_caps(scopes: tuple[Any, ...], limits: tuple[Any, ...], metrics: list[dict[str, Any]],
                   parsed: ParsedRules) -> dict[tuple[str, str], dict[str, Any]]:
    scope_by_id = {scope.scope_id: scope for scope in scopes}
    metric_by_key = {(m["ad_id"], m["scope_id"]): m for m in metrics}
    parsed_by_id = {c.source_id: c for c in parsed.constraints}
    grouped: dict[tuple[str, str], list[Any]] = {}
    for record in limits:
        if record.fundable:
            grouped.setdefault((record.ad_id, record.scope_id), []).append(record)
    resolved: dict[tuple[str, str], dict[str, Any]] = {}
    for key, records in grouped.items():
        latest = max(records, key=lambda r: (r.effective_on, r.reported_on, r.source_id))
        constraint = parsed_by_id.get(latest.source_id)
        metric = metric_by_key.get(key)
        scope = scope_by_id.get(key[1])
        hard_stop = bool(constraint and constraint.hard_stop)
        caps: list[float] = []
        if scope is not None and scope.max_spend_usd is not None:
            caps.append(max(0.0, float(scope.max_spend_usd)))
        ad_cap = latest.max_spend_usd
        if constraint and constraint.spend_cap_usd is not None:
            ad_cap = (constraint.spend_cap_usd if ad_cap is None
                      else min(float(ad_cap), constraint.spend_cap_usd))
        if ad_cap is not None:
            caps.append(max(0.0, float(ad_cap)))

        capacity_spend = None
        if latest.remaining_capacity is not None:
            if metric is not None and metric.get("qualifying_outcomes") and metric.get("spend_usd") is not None:
                observed_cost = float(metric["spend_usd"]) / int(metric["qualifying_outcomes"])
                capacity_spend = max(0, int(latest.remaining_capacity)) * observed_cost
                caps.append(capacity_spend)
            else:
                # No supported conversion from the native count to spend exists.
                # Fail closed for this ad/scope instead of spending past capacity.
                capacity_spend = 0.0
                caps.append(0.0)

        cap = 0.0 if hard_stop else min(caps) if caps else None
        resolved[key] = {
            "cap_usd": round(cap, 2) if cap is not None else None,
            "scope_cap_usd": scope.max_spend_usd if scope is not None else None,
            "ad_cap_usd": round(float(ad_cap), 2) if ad_cap is not None else None,
            "remaining_capacity": latest.remaining_capacity,
            "capacity_cap_usd": round(capacity_spend, 2) if capacity_spend is not None else None,
            "capacity_unit": constraint.remaining_capacity_unit if constraint else "unknown",
            "hard_stop": hard_stop,
            "source_ids": [latest.source_id], "reason": latest.reason,
            "requirements": list(constraint.requirements) if constraint else [],
            "prohibitions": list(constraint.prohibitions) if constraint else [],
            "creative_requirements": list(constraint.creative_requirements) if constraint else [],
        }
    for key, metric in metric_by_key.items():
        if key not in resolved:
            scope = scope_by_id.get(key[1])
            cap = max(0.0, float(scope.max_spend_usd)) if scope and scope.max_spend_usd is not None else None
            resolved[key] = {
                "cap_usd": cap, "scope_cap_usd": scope.max_spend_usd if scope else None,
                "ad_cap_usd": None, "remaining_capacity": None, "capacity_cap_usd": None,
                "capacity_unit": "unknown", "hard_stop": False, "source_ids": [], "reason": None,
                "requirements": [], "prohibitions": [],
                "creative_requirements": [],
            }
    return resolved
