"""Calculate cutoff-safe primary and secondary metrics by ad and placement."""

from __future__ import annotations

from collections import defaultdict
from typing import Any


def calculate_metrics(request: dict[str, str], scopes: tuple[Any, ...], deliveries: tuple[Any, ...],
                      outcomes: tuple[Any, ...], secondary: tuple[Any, ...]) -> list[dict[str, Any]]:
    scope_by_id = {scope.scope_id: scope for scope in scopes}
    outcome_by_delivery = {o.delivery_id: o for o in outcomes
                           if o.event == request["success_event"] and o.stage == "outcome"}
    secondary_by_delivery = {s.delivery_id: s for s in secondary
                             if s.metric == request["secondary_metric"]}
    grouped: dict[tuple[str, str], dict[str, Any]] = defaultdict(lambda: {
        "spend": 0.0, "outcomes": 0, "outcome_known": True, "outcome_pending": False,
        "numerator": 0, "denominator": 0, "secondary_known": True, "secondary_pending": False,
        "source_ids": set(), "delivery_ids": set(), "fundable": True,
    })
    for delivery in deliveries:
        scope = scope_by_id.get(delivery.scope_id)
        if scope is None:
            continue
        group = grouped[(delivery.ad_id, delivery.scope_id)]
        group["fundable"] &= bool(delivery.fundable and scope.fundable)
        group["spend"] += float(delivery.spend_usd)
        group["delivery_ids"].add(delivery.delivery_id)
        group["source_ids"].add(delivery.source_id)
        outcome = outcome_by_delivery.get(delivery.delivery_id)
        if outcome is None or outcome.count is None or outcome.is_pending:
            group["outcome_known"] = False
            group["outcome_pending"] |= bool(outcome and outcome.is_pending)
        else:
            group["outcomes"] += int(outcome.count)
            group["source_ids"].update(outcome.source_ids_considered)
        if outcome is not None:
            group["source_ids"].update(outcome.source_ids_considered)
        sec = secondary_by_delivery.get(delivery.delivery_id)
        if sec is None or sec.is_pending or sec.numerator is None or sec.denominator is None:
            group["secondary_known"] = False
            group["secondary_pending"] |= bool(sec and sec.is_pending)
        else:
            group["numerator"] += int(sec.numerator)
            group["denominator"] += int(sec.denominator)
        if sec is not None:
            group["source_ids"].update(sec.source_ids_considered)

    objective = request["objective"]
    outcome_value = float(request.get("outcome_value_usd") or 0)
    incentive_cost = float(request.get("incentive_cost_usd") or 0)
    operator = request["secondary_operator"]
    limit = float(request["secondary_limit_pct"])
    result = []
    for (ad_id, scope_id), group in sorted(grouped.items()):
        count = group["outcomes"] if group["outcome_known"] else None
        spend = group["spend"]
        if objective == "cost_per_outcome":
            primary = spend / count if count and group["outcome_known"] else None
            unit = "USD"
        elif objective == "net_value":
            primary = count * (outcome_value - incentive_cost) - spend if count is not None else None
            unit = "USD"
        else:  # max_confirmed_outcomes; parse_rules validates the supported objective set.
            primary = float(count) if count is not None else None
            unit = "count"
        denominator = group["denominator"]
        sec_value = 100 * group["numerator"] / denominator if group["secondary_known"] and denominator > 0 else None
        meets = None
        if sec_value is not None:
            meets = sec_value <= limit if operator == "<=" else sec_value >= limit
        if not group["secondary_known"]:
            sec_status = "pending" if group["secondary_pending"] else "unavailable"
        else:
            sec_status = "confirmed" if denominator > 0 else "unavailable"
        result.append({
            "ad_id": ad_id, "scope_id": scope_id, "spend_usd": round(spend, 2),
            "fundable": group["fundable"],
            "qualifying_outcomes": count,
            "primary_value": round(primary, 2) if primary is not None else None,
            "primary_name": objective, "primary_unit": unit,
            "primary_status": "confirmed" if primary is not None else "pending" if group["outcome_pending"] else "unavailable",
            "value_per_spend": round(primary / spend, 4) if primary is not None and spend > 0 else None,
            "secondary_numerator": group["numerator"] if group["secondary_known"] else None,
            "secondary_denominator": denominator if group["secondary_known"] else None,
            "secondary_value": round(sec_value, 2) if sec_value is not None else None,
            "secondary_status": sec_status, "secondary_operator": operator,
            "secondary_limit": limit, "meets_limit": meets,
            "source_ids": sorted(group["source_ids"]), "delivery_ids": sorted(group["delivery_ids"]),
        })
    return result


def is_guardrail_pass(metric: dict[str, Any]) -> bool:
    return bool(metric.get("fundable", True) and metric["primary_value"] is not None
                and metric["meets_limit"] is True)


def ranking_key(metric: dict[str, Any], objective: str) -> tuple[Any, ...]:
    """Return ascending sort keys that prioritize the request's objective."""
    if objective == "cost_per_outcome":
        score = metric["primary_value"] if metric["primary_value"] is not None else float("inf")
        return (score, metric["ad_id"], metric["scope_id"])
    if objective == "net_value":
        score = metric["value_per_spend"] if metric["value_per_spend"] is not None else float("-inf")
        return (-score, metric["ad_id"], metric["scope_id"])
    score = metric["value_per_spend"] if metric["value_per_spend"] is not None else float("-inf")
    return (-score, metric["ad_id"], metric["scope_id"])
