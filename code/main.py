"""Run the deterministic campaign allocation engine for one or all requests."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import re
from typing import Any

from allocation import allocate
from data_access import ReadOnlyDataAccess
from limits import placement_caps
from metrics import calculate_metrics
from rules import CreativeRequirement, ParsedRules, current_limit_records, parse_rules
from llm_layer import LLMEnhancer, usage_report


OUTPUT_FIELDS = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
                 "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]
OBJECTIVES = {"cost_per_outcome", "net_value", "max_confirmed_outcomes"}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _load_requests(requests_path: Path) -> list[dict[str, str]]:
    with requests_path.open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def _make_decision_metrics(metrics: list[dict[str, Any]], request: dict[str, str]) -> list[dict[str, Any]]:
    result = []
    for metric in metrics:
        if not metric.get("fundable", True):
            continue
        primary = {"name": metric["primary_name"], "value": metric["primary_value"],
                   "unit": metric["primary_unit"], "status": metric["primary_status"]}
        record = {"ad_variant_id": metric["ad_id"], "scope": {"scope_id": metric["scope_id"]},
                  "spend_usd": metric["spend_usd"], "qualifying_outcomes": metric["qualifying_outcomes"],
                  "primary": primary,
                  "secondary": {"name": request["secondary_metric"], "value": metric["secondary_value"],
                                "unit": "percent", "status": metric["secondary_status"],
                                "operator": metric["secondary_operator"], "limit": metric["secondary_limit"],
                                "meets_limit": metric["meets_limit"]}}
        if metric["value_per_spend"] is not None:
            record["primary"]["value_per_spend"] = metric["value_per_spend"]
        if metric.get("unit_contribution_usd") is not None:
            record["primary"].update({"unit_contribution_usd": metric["unit_contribution_usd"],
                                      "contribution_source_id": metric["contribution_source_id"],
                                      "contribution_quote": metric["contribution_quote"],
                                      "projected_qualifying_outcomes": metric.get("projected_qualifying_outcomes"),
                                      "reservation_price_usd": metric.get("reservation_price_usd"),
                                      "projection_formula": metric.get("projection_formula")})
        if metric.get("minimum_confirmed_outcomes") is not None:
            record["primary"]["minimum_confirmed_outcomes"] = metric["minimum_confirmed_outcomes"]
            record["primary"]["meets_minimum_confirmed_outcomes"] = metric["meets_minimum_confirmed_outcomes"]
        result.append(record)
    return result


def _arm_findings(ab_records: tuple[Any, ...], deliveries: tuple[Any, ...], outcomes: tuple[Any, ...],
                  secondary: tuple[Any, ...], metrics: list[dict[str, Any]], request: dict[str, str]) -> list[dict[str, Any]]:
    delivery_by_id = {d.delivery_id: d for d in deliveries}
    outcome_by_id = {o.delivery_id: o for o in outcomes
                     if o.event == request["success_event"] and o.stage == "outcome"}
    secondary_by_id = {s.delivery_id: s for s in secondary if s.metric == request["secondary_metric"]}
    metric_by_key = {(m["ad_id"], m["scope_id"]): m for m in metrics}
    groups: dict[str, list[Any]] = {}
    for record in ab_records:
        groups.setdefault(record.comparison_id, []).append(record)
    result = []
    for comparison_id, rows in sorted(groups.items()):
        arms: dict[str, list[Any]] = {}
        for record in rows:
            arms.setdefault(record.arm_id, []).append(record)
        if len(arms) < 2:
            continue
        arm_results = []
        for arm_id, assigned in sorted(arms.items()):
            spend = count = numerator = denominator = 0
            outcomes_known = secondary_known = True
            delivery_ids = []
            for assignment in assigned:
                delivery = delivery_by_id.get(assignment.delivery_id)
                if delivery is None:
                    continue
                delivery_ids.append(delivery.delivery_id)
                spend += float(delivery.spend_usd)
                outcome = outcome_by_id.get(delivery.delivery_id)
                if outcome is None or outcome.is_pending or outcome.count is None:
                    outcomes_known = False
                else:
                    count += int(outcome.count)
                metric = secondary_by_id.get(delivery.delivery_id)
                if metric is None or metric.is_pending or metric.numerator is None or metric.denominator is None:
                    secondary_known = False
                else:
                    numerator += int(metric.numerator)
                    denominator += int(metric.denominator)
            arm_metric = metric_by_key.get((assigned[0].ad_id, assigned[0].scope_id))
            rate = 100 * numerator / denominator if secondary_known and denominator else None
            arm_results.append({
                "arm_id": arm_id, "ad_variant_id": assigned[0].ad_id,
                "delivery_ids": sorted(delivery_ids), "spend_usd": round(spend, 2),
                "qualifying_outcomes": count if outcomes_known else None,
                "cost_per_outcome_usd": round(spend / count, 2) if outcomes_known and count else None,
                "secondary_rate_pct": round(rate, 2) if rate is not None else None,
                "secondary_counts": {"numerator": numerator, "denominator": denominator} if rate is not None else None,
                "secondary_meets_limit": arm_metric["meets_limit"] if arm_metric else None,
                "secondary_status": "confirmed" if rate is not None else "pending" if not secondary_known else "unavailable",
            })
        first = rows[0]
        changed = re.search(r"(The attachment changed[^.]*\.)", first.changed_element)
        fixed = re.search(r"Both arms shared ([^.]*\.)", first.held_fixed)
        result.append({"status": "analyzed", "comparison_id": comparison_id,
                       "arms": [arm["arm_id"] for arm in arm_results],
                       "varied": [changed.group(1) if changed else first.changed_element],
                       "held_fixed": [fixed.group(1) if fixed else first.held_fixed],
                       "arm_results": arm_results,
                       "source_ids": sorted(record.source_id for record in rows)})
    return result


def _proposed_test(question: str) -> bool:
    # Do not turn a gated or contingent request into an unconditional test plan.
    if re.search(r"\b(?:only\s+if|unless|provided\s+that|subject\s+to)\b", question, re.I):
        return False
    return bool(re.search(r"\b(?:propose|proposed|draft|sketch|follow.up|testable|recommend)\b.{0,180}\b(?:test|experiment|trial)\b",
                          question, re.I | re.S))


def _decision_deadline_ok(rules: ParsedRules) -> bool | None:
    terms = rules.test_terms
    if not terms.dates or terms.delivery_days is None or terms.reporting_days is None or not rules.decision_deadline:
        return None
    try:
        start = max(__import__("datetime").date.fromisoformat(x) for x in terms.dates)
        done = start.fromordinal(start.toordinal() + terms.delivery_days + terms.reporting_days)
        return done <= __import__("datetime").date.fromisoformat(rules.decision_deadline)
    except ValueError:
        return None


def build_case(data: ReadOnlyDataAccess, request: dict[str, str],
               creative_clearance: dict[str, list[dict[str, Any]]] | None = None,
               extracted_conditions: list[dict[str, Any]] | None = None,
               condition_audit: dict[str, Any] | None = None) -> tuple[dict[str, str], dict[str, Any]]:
    cutoff = request["as_of"]
    scope_set = data.get_scopes(request["case_id"], cutoff)
    delivery_set = data.get_deliveries(request["case_id"], cutoff)
    outcome_set = data.get_outcomes(request["case_id"], cutoff, request["success_event"])
    secondary_set = data.get_secondary(request["case_id"], cutoff, request["secondary_metric"])
    limit_set = data.get_limits(request["case_id"], cutoff)
    ab_set = data.get_ab_tests(request["case_id"], cutoff)
    video_set = data.get_video_segments(request["case_id"], cutoff)
    rules = parse_rules(request, limit_set.client)
    signed_limits = {record.source_id: record for record in current_limit_records(limit_set.client, cutoff)
                     if record.fundable and "signed" in (record.reason or "").casefold()
                     and not re.search(r"\b(?:preliminary|superseded|unapproved|draft|proposed)\b",
                                       record.reason or "", re.I)
                     and record.effective_on <= cutoff and record.reported_on <= cutoff}
    source_texts = [{"source_id": "question", "text": request.get("question", "")}] + [
        {"source_id": record.source_id, "text": record.reason or ""} for record in signed_limits.values()]
    candidate_ids = ({scope.scope_id for scope in scope_set.client}
                     | {delivery.ad_id for delivery in delivery_set.client})
    from condition_rules import (apply_allocation_constraints, apply_minimum_outcome_conditions,
                                 validate_allocation_conditions)
    validated_conditions, rejected_conditions = validate_allocation_conditions(
        extracted_conditions or [], source_texts, candidate_ids, request, limit_set.client)
    active_creative_requirements = list(rules.creative_requirements)
    for condition in validated_conditions:
        if condition["condition_type"] != "creative_clearance":
            continue
        record = signed_limits[condition["source_id"]]
        active_creative_requirements.append(CreativeRequirement(
            record.source_id, record.ad_id, record.scope_id, condition["exact_quote"],
            record.effective_on, record.reported_on))
    active_creative_requirements = list({(item.source_id, item.ad_id, item.scope_id, item.exact_quote): item
                                         for item in active_creative_requirements}.values())
    scopes, deliveries = scope_set.client, delivery_set.client
    closed_regions = {region.casefold() for region in rules.closed_regions}
    request_metrics = dict(request)
    request_metrics["_net_value_terms"] = [
        {"ad_id": term.ad_id, "scope_id": term.scope_id, "contribution_usd": term.contribution_usd,
         "source_id": term.source_id, "quote": term.quote,
         "effective_on": term.effective_on, "reported_on": term.reported_on,
         "reservation_price_usd": term.reservation_price_usd}
        for term in rules.net_value_terms
    ]
    request_metrics["_net_value_projection_formula"] = rules.net_value_projection_formula
    active_minimum, minimum_by_ad = apply_minimum_outcome_conditions(
        rules.minimum_confirmed_outcomes, validated_conditions)
    request_metrics["_minimum_confirmed_outcomes"] = active_minimum
    request_metrics["_minimum_confirmed_outcomes_by_ad"] = minimum_by_ad
    metrics = calculate_metrics(request_metrics, scopes, deliveries, outcome_set.client, secondary_set.client)
    caps = placement_caps(scopes, limit_set.client, metrics, rules)
    apply_allocation_constraints(caps, validated_conditions)
    clearance_trace: dict[str, list[dict[str, Any]]] = {}
    clearance_by_key = creative_clearance or {}
    for requirement in active_creative_requirements:
        key = f"{requirement.ad_id}|{requirement.scope_id}"
        records = clearance_by_key.get(key, [])
        assessed = next((item for item in records if item.get("source_id") == requirement.source_id
                         and item.get("requirement_quote") == requirement.exact_quote), None)
        if assessed is None:
            assessed = {"status": "unclear", "source_id": requirement.source_id,
                        "requirement_quote": requirement.exact_quote,
                        "reason": "No validated media clearance assessment is available.", "evidence": []}
        clearance_trace.setdefault(key, []).append(assessed)
        placement = caps.get((requirement.ad_id, requirement.scope_id))
        metric = next((item for item in metrics if item["ad_id"] == requirement.ad_id
                       and item["scope_id"] == requirement.scope_id), None)
        if metric is not None:
            metric.setdefault("creative_clearance_status", []).append(assessed.get("status", "unclear"))
            if assessed.get("status") != "complies":
                metric["fundable"] = False
        if placement is not None:
            placement.setdefault("creative_clearance", []).append(assessed)
            if assessed.get("status") != "complies":
                placement["hard_stop"] = True
                placement["cap_usd"] = 0.0
                placement.setdefault("prohibitions", []).append(
                    "Signed creative clearance is " + str(assessed.get("status", "unclear")) + "; do not fund.")
    closed_scope_ids = {scope.scope_id for scope in scopes
                        if scope.region and scope.region.casefold() in closed_regions}
    for (ad_id, scope_id), placement in caps.items():
        if scope_id in closed_scope_ids:
            placement["hard_stop"] = True
            placement["cap_usd"] = 0.0
            placement.setdefault("prohibitions", []).append("Request question states this region has no open inventory.")
    allocation_valid = (request.get("objective") in OBJECTIVES
                        and request.get("secondary_operator") in {"<=", ">="})
    try:
        allocation_valid &= float(request.get("budget_usd", "")) >= 0
        float(request.get("secondary_limit_pct", ""))
        if request.get("objective") == "net_value":
            if request.get("outcome_value_usd"):
                float(request["outcome_value_usd"])
            elif not rules.net_value_terms:
                raise ValueError("net_value requires an outcome value or cutoff-valid signed per-ad contribution")
            float(request.get("incentive_cost_usd") or 0)
    except (TypeError, ValueError):
        allocation_valid = False
    if allocation_valid:
        allocation_request = dict(request)
        allocation_request["_exclusive_reservation"] = rules.exclusive_reservation
        allocations, unallocated, guardrails = allocate(allocation_request, metrics, caps)
    else:
        allocations, unallocated = [], max(0.0, float(request.get("budget_usd") or 0))
        _, _, guardrails = allocate({**request, "budget_usd": "0"}, metrics, caps)

    completed = _arm_findings(ab_set.client, deliveries, outcome_set.client, secondary_set.client, metrics, request)
    creative: list[dict[str, Any]] = []
    proposed: list[dict[str, Any]] = []
    if _proposed_test(request.get("question", "")):
        eligible_segments = [record for record in video_set.client if record.fundable and record.cta_clicks is not None
                             and record.playbacks_at_start > 0]
        if eligible_segments:
            segment = max(eligible_segments, key=lambda record: (record.cta_clicks / record.playbacks_at_start,
                                                                  record.cta_clicks, -record.segment_start_ms))
            start_sec, end_sec = segment.segment_start_ms // 1000, (segment.segment_end_ms + 999) // 1000
            timestamp = f"{start_sec // 60:02d}:{start_sec % 60:02d}-{end_sec // 60:02d}:{end_sec % 60:02d}"
            creative.append({"ad_variant_id": segment.ad_id, "element": "video opening",
                             "proposed_change": "Test moving the video segment with the highest observed CTA-click rate to the opening.",
                             "reference": timestamp})
            test = {"status": "proposed", "comparison_id": None,
                    "arms": ["current creative", "selected edit"], "varied": ["the requested test element"],
                    "held_fixed": ["audience", "placement", "offer", "remaining creative"],
                    "decision_rule": f"Adopt the change only if {request['objective']} improves and the secondary guardrail meets its stated operator and limit after results settle.",
                    "timestamp": timestamp}
        else:
            test = {"status": "proposed", "comparison_id": None,
                    "arms": ["current version", "proposed version"],
                    "varied": ["the element described in the request"],
                    "held_fixed": ["audience", "placement", "other creative elements"],
                    "decision_rule": f"Adopt the change only if {request['objective']} improves and the secondary guardrail meets its stated operator and limit after results settle."}
        terms = rules.test_terms
        if terms.total_cost_usd is not None:
            test.update({"arms_count": 2,
                         "estimated_media_per_arm_usd": round(terms.media_per_arm_usd, 2),
                         "estimated_setup_fee_usd": round(terms.setup_fee_usd, 2),
                         "estimated_cost_usd": round(terms.total_cost_usd, 2),
                         "available_for_test_usd": round(unallocated, 2),
                         "fits_budget": unallocated + 1e-9 >= terms.total_cost_usd})
            if unallocated < terms.total_cost_usd:
                test["shortfall_usd"] = round(terms.total_cost_usd - unallocated, 2)
        if terms.minimum_sample_per_arm is not None:
            test["minimum_sample_per_arm"] = terms.minimum_sample_per_arm
        if terms.available_capacity_per_arm is not None:
            test["available_capacity_per_arm"] = terms.available_capacity_per_arm
        if terms.assignments_per_arm_per_day is not None:
            test["assignments_per_arm_per_day"] = terms.assignments_per_arm_per_day
        if terms.delivery_days is not None:
            test["delivery_days"] = terms.delivery_days
        if terms.reporting_days is not None:
            test["reporting_days"] = terms.reporting_days
        fits_deadline = _decision_deadline_ok(rules)
        if fits_deadline is not None:
            test["fits_deadline"] = fits_deadline
        proposed.append(test)

    refs: dict[str, str] = {}
    brief = data.get_brief(request["campaign_id"])
    if brief:
        refs[brief.source_id] = "Campaign brief and objective context"
    for scope in scope_set.client:
        refs[scope.source_id] = "Client placement eligibility and spend cap"
    for metric in metrics:
        refs.update({source_id: f"Performance evidence for {metric['ad_id']} in {metric['scope_id']}"
                     for source_id in metric["source_ids"]})
    for term in rules.net_value_terms:
        refs[term.source_id] = f"Signed per-ad contribution effective {term.effective_on}, reported {term.reported_on}: {term.quote}"
    for key, assessments in clearance_trace.items():
        for assessment in assessments:
            media_source_id = assessment.get("media_source_id")
            if media_source_id:
                refs[media_source_id] = "Delivered creative inspected for signed placement clearance"
            refs[assessment["source_id"]] = (f"Signed creative requirement effective for {key}: "
                                              f"{assessment['requirement_quote']}")
            for evidence in assessment.get("evidence", []):
                if media_source_id:
                    refs[media_source_id] = (f"{evidence.get('locator', 'visual evidence')}: "
                                             f"{evidence.get('observation', 'Delivered creative visual evidence')}")
    for item in completed:
        refs.update({source_id: "Completed comparison assignment record" for source_id in item["source_ids"]})
    refs.update({record.source_id: "Applicable ad spend, capacity, approval, or test rule"
                 for record in limit_set.client})
    if rules.test_terms.requested_by_question:
        refs["question"] = "Test cost, sample, and timing terms parsed from the request question"
    pending_after_deadline = next((record for record in secondary_set.client if record.is_pending
                                   and record.settles_on and request.get("decision_deadline")
                                   and record.settles_on > request["decision_deadline"]), None)
    if pending_after_deadline:
        refs[pending_after_deadline.source_id] = "Pending secondary result settles after the decision deadline"
    rationale = (f"Ranked eligible placements for {request['objective']}, applied the request's inclusive secondary guardrail, "
                 f"and enforced the budget and applicable placement limits. Unsupported, pending, or failing placements receive no allocation.")
    if pending_after_deadline:
        rationale += (f" A pending secondary report settles {pending_after_deadline.settles_on}, after the decision deadline "
                      f"({request['decision_deadline']}).")
    if rules.errors:
        rationale += " Some rule text could not be validated; see the trace before relying on proposed test terms."
    unclear_clearance = [key for key, assessments in clearance_trace.items()
                         if any(item.get("status") == "unclear" for item in assessments)]
    failed_clearance = [key for key, assessments in clearance_trace.items()
                        if any(item.get("status") == "does_not" for item in assessments)]
    if unclear_clearance:
        rationale += " Creative clearance is unclear for " + ", ".join(unclear_clearance) + "; those ads were not funded."
    if failed_clearance:
        rationale += " Creative clearance failed for " + ", ".join(failed_clearance) + "; those ads were not funded."
    rationale += f" Unallocated budget: {unallocated:.2f} USD."
    row = {"case_id": request["case_id"], "allocations_json": _json(allocations),
           "unallocated_budget_usd": f"{unallocated:.2f}",
           "decision_metrics_json": _json(_make_decision_metrics(metrics, request)),
           "creative_recommendations_json": _json(creative), "comparisons_json": _json(completed + proposed),
           "evidence_refs_json": _json([{"source_id": sid, "detail": detail} for sid, detail in sorted(refs.items())]),
           "rationale": rationale}
    trace = {"case_id": request["case_id"], "as_of": cutoff, "model_calls": 0,
             "parsed_rules": rules.to_dict(), "allocation_valid": allocation_valid,
             "source_ids": sorted(refs), "metrics": metrics,
             "placement_caps": {f"{ad_id}|{scope_id}": cap for (ad_id, scope_id), cap in caps.items()},
             "guardrails": guardrails, "allocations": allocations,
             "creative_clearance": clearance_trace,
             "allocation_conditions": validated_conditions,
             "condition_extraction": {"accepted": len(validated_conditions),
                                      "rejected": len(rejected_conditions),
                                      "rejections": rejected_conditions,
                                      "model_status": (condition_audit or {}).get("status", "not_requested")},
             "unallocated_budget_usd": unallocated, "output_row": row}
    return row, trace


def _within_sample_output(path: Path, root: Path) -> Path:
    resolved_root = root.resolve()
    resolved = path.resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise ValueError(f"generated artifacts must remain under {resolved_root}")
    return resolved


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case-id")
    parser.add_argument("--case-ids", nargs="+")
    parser.add_argument("--llm", action="store_true", help="Enhance only interpretation, recommendations, and rationale")
    parser.add_argument("--requests", type=Path, default=Path("dataset/sample_marketing_requests.csv"))
    parser.add_argument("--dataset", type=Path, default=Path("dataset"))
    parser.add_argument("--output", type=Path, default=Path("sample_output/run/output.csv"))
    parser.add_argument("--traces", type=Path, default=Path("sample_output/run/traces"))
    args = parser.parse_args()
    sample_root = Path("sample_output")
    output_path = _within_sample_output(args.output, sample_root)
    traces_path = _within_sample_output(args.traces, sample_root)
    requests = _load_requests(args.requests)
    if args.case_id:
        requests = [request for request in requests if request["case_id"] == args.case_id]
    if args.case_ids:
        requested_ids = set(args.case_ids)
        requests = [request for request in requests if request["case_id"] in requested_ids]
    if not requests:
        raise ValueError(f"No requests found for case_id {args.case_id!r}")
    data = ReadOnlyDataAccess(args.dataset)
    enhancer = (LLMEnhancer(args.dataset, Path("sample_output/media_cache"),
                            Path("sample_output/llm_usage.json"), cap_usd=10.0)
                if args.llm else None)
    calls_at_start = len(enhancer.budget.report()["calls"]) if enhancer else 0
    rows = []
    for request in requests:
        clearance_results = None
        extracted_conditions = None
        condition_audit = None
        clearance_audit = None
        if enhancer:
            limits = data.get_limits(request["case_id"], request["as_of"]).client
            rules = parse_rules(request, limits)
            scopes = data.get_scopes(request["case_id"], request["as_of"]).client
            deliveries = data.get_deliveries(request["case_id"], request["as_of"]).client
            candidate_ids = {scope.scope_id for scope in scopes} | {delivery.ad_id for delivery in deliveries}
            extracted_conditions, condition_audit = enhancer.extract_allocation_conditions(
                request, limits, candidate_ids)
            requirements = list(rules.creative_requirements)
            signed_limits = {item.source_id: item for item in current_limit_records(limits, request["as_of"])
                             if item.fundable
                             and "signed" in (item.reason or "").casefold()
                             and not re.search(r"\b(?:preliminary|superseded|unapproved|draft|proposed)\b",
                                               item.reason or "", re.I)
                             and item.effective_on <= request["as_of"] and item.reported_on <= request["as_of"]}
            for condition in extracted_conditions:
                if condition.get("condition_type") == "creative_clearance":
                    record = signed_limits.get(condition["source_id"])
                    if record:
                        requirements.append(CreativeRequirement(
                            record.source_id, record.ad_id, record.scope_id, condition["exact_quote"],
                            record.effective_on, record.reported_on))
            requirements = list({(item.source_id, item.ad_id, item.scope_id, item.exact_quote): item
                                 for item in requirements}.values())
            clearance_results, clearance_audit = enhancer.assess_case_clearances(
                tuple(requirements), request, data)
        row, trace = build_case(data, request, clearance_results, extracted_conditions, condition_audit)
        if enhancer:
            trace["clearance_run"] = clearance_audit
            calls_before = len(enhancer.budget.report()["calls"])
            enhanced_row, llm_trace = enhancer.enhance_case(request, row, trace, data)
            row = enhanced_row
            trace["llm"] = llm_trace
            trace["model_calls"] = len(enhancer.budget.report()["calls"]) - calls_before
        rows.append(row)
        (traces_path / f"{request['case_id']}.json").parent.mkdir(parents=True, exist_ok=True)
        (traces_path / f"{request['case_id']}.json").write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=OUTPUT_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps({"request_count": len(rows), "output": str(output_path),
                      "traces": str(traces_path),
                      "model_calls": (len(enhancer.budget.report()["calls"]) - calls_at_start) if enhancer else 0,
                      "llm_usage": usage_report(Path("sample_output/llm_usage.json")) if enhancer else None}, indent=2))


if __name__ == "__main__":
    main()
