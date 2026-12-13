"""Parse request and ad-limit prose into an auditable, validated rule schema.

The parser intentionally keeps raw text and reports partial interpretations;
unrecognized numeric terms are never silently promoted into constraints.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
import re
from typing import Any


_NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "twenty-one": 21, "twenty two": 22,
    "twenty-three": 23, "twenty four": 24, "twenty-five": 25,
    "thirty": 30, "forty-eight": 48, "seventy-two": 72,
}
_NUM = r"(?:\d+(?:\.\d+)?|" + "|".join(re.escape(x) for x in sorted(_NUMBER_WORDS, key=len, reverse=True)) + r")"


def _number(value: str) -> float:
    text = value.casefold().strip()
    if text in _NUMBER_WORDS:
        return float(_NUMBER_WORDS[text])
    return float(text.replace(",", ""))


def _unique_number(values: list[float], name: str, errors: list[str]) -> float | None:
    unique = sorted(set(values))
    if len(unique) > 1:
        errors.append(f"conflicting values for {name}: {unique}")
        return None
    return unique[0] if unique else None


def current_limit_records(limits: tuple[Any, ...], as_of: str) -> tuple[Any, ...]:
    """Return the latest fundable limit record per ad/placement at the request cutoff."""
    try:
        cutoff = date.fromisoformat(as_of)
    except ValueError:
        return ()
    grouped: dict[tuple[str, str], list[Any]] = {}
    for record in limits:
        if not getattr(record, "fundable", False):
            continue
        try:
            effective = date.fromisoformat(record.effective_on)
            reported = date.fromisoformat(record.reported_on)
        except (TypeError, ValueError):
            continue
        if effective <= cutoff and reported <= cutoff:
            grouped.setdefault((record.ad_id, record.scope_id), []).append(record)
    latest = [max(records, key=lambda item: (item.effective_on, item.reported_on, item.source_id))
              for records in grouped.values()]
    return tuple(sorted(latest, key=lambda item: (item.ad_id, item.scope_id, item.source_id)))


def _extract_net_value_terms(question: str, limits: tuple[Any, ...], as_of: str) -> tuple[NetValueTerm, ...]:
    """Read signed per-ad contribution terms from cutoff-visible request/limit records."""
    try:
        cutoff = date.fromisoformat(as_of)
    except ValueError:
        return ()
    found: list[NetValueTerm] = []
    unsafe = re.compile(r"\b(?:unapproved|not approved|draft|proposed|next[ -]cycle|future revision|superseded)\b", re.I)
    ad_value = re.compile(
        r"\$\s*([\d,]+(?:\.\d{1,2})?)\s*(?:per qualifying\s+(?:unit|order)\s+)?(?:for|to)\s+(ad_[A-Za-z0-9_-]+)", re.I)
    for sentence in (s.strip() for s in re.split(r"(?<=[.!?])\s+", question) if s.strip()):
        if not re.search(r"\b(?:signed|published)\b.*\bcontribution\b|\bcontribution terms\b", sentence, re.I):
            continue
        if unsafe.search(sentence):
            continue
        effective_match = re.search(
            r"\b(?:published\s+and\s+)?effective\s+on\s+(20\d{2}-\d{2}-\d{2})\b", sentence, re.I)
        if not effective_match:
            continue
        try:
            effective = date.fromisoformat(effective_match.group(1))
        except ValueError:
            continue
        if effective > cutoff:
            continue
        for match in ad_value.finditer(sentence):
            found.append(NetValueTerm(match.group(2), float(match.group(1).replace(",", "")),
                                      "question", sentence, effective.isoformat(), as_of))

    for record in limits:
        if not getattr(record, "fundable", False):
            continue
        try:
            effective = date.fromisoformat(record.effective_on)
            reported = date.fromisoformat(record.reported_on)
        except (TypeError, ValueError):
            continue
        if effective > cutoff or reported > cutoff:
            continue
        raw = record.reason or ""
        if not re.search(r"\bsigned\b", raw, re.I):
            continue
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", raw) if s.strip()]
        booking = re.search(r"\bfull\s+\$\s*([\d,]+(?:\.\d{1,2})?)\s+booking\b", raw, re.I)
        reservation = float(booking.group(1).replace(",", "")) if booking else None
        for sentence in sentences:
            if unsafe.search(sentence):
                continue
            contribution = re.search(
                r"\bcontribution\s+is\s+\$\s*([\d,]+(?:\.\d{1,2})?)\s+per qualifying\s+(?:unit|order)\b",
                sentence, re.I)
            if contribution:
                found.append(NetValueTerm(record.ad_id, float(contribution.group(1).replace(",", "")),
                                          record.source_id, sentence, effective.isoformat(), reported.isoformat(),
                                          record.scope_id, reservation))

    grouped: dict[tuple[str, str | None], list[NetValueTerm]] = {}
    for term in found:
        grouped.setdefault((term.ad_id, term.scope_id), []).append(term)
    resolved: list[NetValueTerm] = []
    for candidates in grouped.values():
        latest_date = max((x.effective_on, x.reported_on) for x in candidates)
        latest = [x for x in candidates if (x.effective_on, x.reported_on) == latest_date]
        if len({(x.contribution_usd, x.reservation_price_usd) for x in latest}) == 1:
            # The user request has precedence over an equally dated source record.
            resolved.append(sorted(latest, key=lambda x: (x.source_id != "question", x.source_id))[0])
    return tuple(sorted(resolved, key=lambda x: (x.ad_id, x.scope_id or "", x.source_id)))


@dataclass(frozen=True)
class ParsedConstraint:
    source_id: str
    raw_text: str
    kind: str
    hard_stop: bool
    spend_cap_usd: float | None = None
    remaining_capacity_unit: str = "unknown"
    requirements: tuple[str, ...] = ()
    prohibitions: tuple[str, ...] = ()
    creative_requirements: tuple[str, ...] = ()


@dataclass(frozen=True)
class CreativeRequirement:
    source_id: str
    ad_id: str
    scope_id: str
    exact_quote: str
    effective_on: str
    reported_on: str


@dataclass(frozen=True)
class QuestionCondition:
    source_id: str
    text: str
    kind: str
    parsed_value: str | None = None


@dataclass(frozen=True)
class NetValueTerm:
    ad_id: str
    contribution_usd: float
    source_id: str
    quote: str
    effective_on: str
    reported_on: str
    scope_id: str | None = None
    reservation_price_usd: float | None = None


@dataclass(frozen=True)
class TestTerms:
    media_per_arm_usd: float | None = None
    setup_fee_usd: float = 0.0
    minimum_sample_per_arm: int | None = None
    available_capacity_per_arm: int | None = None
    assignments_per_arm_per_day: int | None = None
    delivery_days: int | None = None
    reporting_days: int | None = None
    dates: tuple[str, ...] = ()
    requested_by_question: bool = False
    source_ids: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def total_cost_usd(self) -> float | None:
        return None if self.media_per_arm_usd is None else 2 * self.media_per_arm_usd + self.setup_fee_usd


@dataclass(frozen=True)
class ParsedRules:
    schema_version: str
    request_id: str
    as_of: str
    decision_deadline: str | None
    objective: str
    secondary_operator: str
    secondary_limit: float
    test_terms: TestTerms
    constraints: tuple[ParsedConstraint, ...]
    question_conditions: tuple[QuestionCondition, ...]
    minimum_confirmed_outcomes: int | None
    net_value_terms: tuple[NetValueTerm, ...]
    net_value_projection_formula: str | None
    exclusive_reservation: bool
    creative_requirements: tuple[CreativeRequirement, ...]
    closed_regions: tuple[str, ...]
    assumptions: tuple[str, ...]
    errors: tuple[str, ...]
    status: str
    raw_question: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"test_terms": asdict(self.test_terms)}


def _extract_test_terms(question: str, limits: tuple[Any, ...], request: dict[str, str], errors: list[str]) -> TestTerms:
    texts = [("question", question, request.get("as_of", "")[:4])] + [
        (x.source_id, x.reason or "", (x.effective_on or request.get("as_of", ""))[:4]) for x in limits]
    arm_costs: list[float] = []
    setup_fees: list[float] = []
    samples: list[float] = []
    capacities: list[float] = []
    daily: list[float] = []
    delivery_days: list[float] = []
    reporting_days: list[float] = []
    dates: set[str] = set()
    sources: set[str] = set()
    test_requested = bool(re.search(r"\b(test|experiment|trial|two.arm|per.arm)\b", question, re.I))

    for source_id, text, anchor_year in texts:
        source_has_test_term = False
        for match in re.finditer(r"\$\s*(\d+(?:\.\d{1,2})?)\s*(?:USD)?\s*(?:(?:of\s+)?media\s+)?[-\s]*(?:per[ -]+arm|for\s+each\s+arm)", text, re.I):
            arm_costs.append(float(match.group(1)))
            source_has_test_term = True
        setup_patterns = (
            r"\$\s*(\d+(?:\.\d{1,2})?)\s*(?:USD)?\s*(?:one[ -]time\s+(?:setup|fee)(?:\s+fee)?|setup(?:\s+fee)?\s*(?:charge|fee)?)",
            r"setup(?:\s+fee)?\s+(?:is|of|costs?)\s+\$\s*(\d+(?:\.\d{1,2})?)\s*(?:once|one[ -]time)?",
        )
        for setup_pattern in setup_patterns:
            for match in re.finditer(setup_pattern, text, re.I):
                setup_fees.append(float(match.group(1)))
                source_has_test_term = True
        sample_pattern = (r"(?:minimum\s+)?(?:sample(?:\s+size)?(?:\s+of)?|slot\s+takes|takes)?\s*(" + _NUM +
                          r")\s+(?:distinct\s+|unique\s+|eligible\s+)*(?:people|recipients|participants|users|customers|subjects)\s+per\s+arm")
        for match in re.finditer(sample_pattern, text, re.I):
            samples.append(_number(match.group(1)))
            source_has_test_term = True
        for match in re.finditer(r"each\s+arm\s+(?:must\s+)?(?:book|include|enroll|recruit)\s+(" + _NUM +
                                 r")\s+(?:distinct\s+|unique\s+|eligible\s+)*(?:people|recipients|participants|users|customers|subjects)", text, re.I):
            samples.append(_number(match.group(1)))
            source_has_test_term = True
        for match in re.finditer(r"(?:available\s+|capacity(?:\s+of)?\s+)(" + _NUM + r")\s+per\s+arm|(" + _NUM + r")\s+available\s+per\s+arm", text, re.I):
            capacities.append(_number(match.group(1) or match.group(2)))
            source_has_test_term = True
        for match in re.finditer(r"(" + _NUM + r")\s+(?:assigned|assignments?|people|recipients)\s+per\s+arm\s+(?:each|per)\s+day", text, re.I):
            daily.append(_number(match.group(1)))
            source_has_test_term = True
        for match in re.finditer(r"(" + _NUM + r")\s+(?:full\s+)?delivery\s+days?", text, re.I):
            delivery_days.append(_number(match.group(1)))
            source_has_test_term = True
        for match in re.finditer(r"(" + _NUM + r")\s+(?:full\s+)?(?:reporting|review|claims.review)\s+days?", text, re.I):
            reporting_days.append(_number(match.group(1)))
            source_has_test_term = True
        for match in re.finditer(r"(" + _NUM + r")\s+days?\s+after\s+delivery\s+for\s+(?:the\s+)?(?:claims\s+)?review", text, re.I):
            reporting_days.append(_number(match.group(1)))
            source_has_test_term = True
        for match in re.finditer(r"(" + _NUM + r")\s+days?\s+after\s+delivery\s+for\s+[^.]*\breports?\b", text, re.I):
            reporting_days.append(_number(match.group(1)))
            source_has_test_term = True
        dates.update(re.findall(r"\b20\d{2}-\d{2}-\d{2}\b", text))
        month_names = {"jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3,
                       "march": 3, "apr": 4, "april": 4, "may": 5, "jun": 6,
                       "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8,
                       "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10,
                       "nov": 11, "november": 11, "dec": 12, "december": 12}
        for match in re.finditer(r"\b(" + "|".join(month_names) + r")\s+(\d{1,2})(?:,?\s+(20\d{2}))?\b", text, re.I):
            year = int(match.group(3) or anchor_year or 0)
            month, day = month_names[match.group(1).casefold()], int(match.group(2))
            if year:
                try:
                    dates.add(date(year, month, day).isoformat())
                except ValueError:
                    errors.append(f"invalid calendar date: {match.group(0)}")
            else:
                errors.append(f"date missing a year: {match.group(0)}")
        if source_has_test_term:
            sources.add(source_id)

    arm_cost = _unique_number(arm_costs, "test media per arm", errors)
    setup_fee = _unique_number(setup_fees, "test setup fee", errors)
    sample = _unique_number(samples, "minimum sample per arm", errors)
    # Capacity values can describe different ads, slots, or explicitly alternative
    # plans. Never collapse those into one usable request-level number.
    unique_capacities = sorted(set(capacities))
    capacity_warnings: list[str] = []
    if len(unique_capacities) > 1:
        capacity = None
        capacity_warnings.append(
            "multiple available-capacity values describe different records or alternatives; "
            "capacity left unresolved and raw source text retained"
        )
    else:
        capacity = unique_capacities[0] if unique_capacities else None
    daily_capacity = _unique_number(daily, "assignments per arm per day", errors)
    delivery = _unique_number(delivery_days, "delivery days", errors)
    reporting = _unique_number(reporting_days, "reporting days", errors)

    for name, value in (("media per arm", arm_cost), ("setup fee", setup_fee),
                        ("sample size", sample), ("arm capacity", capacity),
                        ("daily capacity", daily_capacity), ("delivery days", delivery),
                        ("reporting days", reporting)):
        if value is not None and value < 0:
            errors.append(f"{name} cannot be negative")
    for name, value in (("sample size", sample), ("arm capacity", capacity),
                        ("daily capacity", daily_capacity), ("delivery days", delivery),
                        ("reporting days", reporting)):
        if value is not None and not value.is_integer():
            errors.append(f"{name} must be a whole number")
    for value in dates:
        try:
            date.fromisoformat(value)
        except ValueError:
            errors.append(f"invalid date in rule text: {value}")
    if "decision_deadline" in request and request["decision_deadline"]:
        try:
            if date.fromisoformat(request["decision_deadline"]) < date.fromisoformat(request["as_of"]):
                errors.append("decision deadline precedes as_of")
        except ValueError:
            errors.append("as_of or decision_deadline is not an ISO date")

    return TestTerms(
        media_per_arm_usd=arm_cost, setup_fee_usd=setup_fee or 0.0,
        minimum_sample_per_arm=int(sample) if sample is not None and sample.is_integer() else None,
        available_capacity_per_arm=int(capacity) if capacity is not None and capacity.is_integer() else None,
        assignments_per_arm_per_day=int(daily_capacity) if daily_capacity is not None and daily_capacity.is_integer() else None,
        delivery_days=int(delivery) if delivery is not None and delivery.is_integer() else None,
        reporting_days=int(reporting) if reporting is not None and reporting.is_integer() else None,
        dates=tuple(sorted(dates)), requested_by_question=test_requested,
        source_ids=tuple(sorted(sources)), warnings=tuple(capacity_warnings),
    )


def parse_rules(request: dict[str, str], limits: tuple[Any, ...]) -> ParsedRules:
    errors: list[str] = []
    objective = request.get("objective", "")
    if objective not in {"cost_per_outcome", "net_value", "max_confirmed_outcomes"}:
        errors.append(f"unsupported objective: {objective!r}")
    operator = request.get("secondary_operator", "")
    if operator not in {"<=", ">="}:
        errors.append(f"unsupported secondary operator: {operator!r}")
    try:
        limit = float(request.get("secondary_limit_pct", ""))
        if limit < 0:
            errors.append("secondary limit cannot be negative")
    except (TypeError, ValueError):
        limit = 0.0
        errors.append("secondary limit must be numeric")

    constraints: list[ParsedConstraint] = []
    assumptions: list[str] = []
    closed_regions: set[str] = set()
    question = request.get("question", "")
    question_conditions = []
    condition_rx = re.compile(
        r"\b(?:only\s+if|unless|provided\s+that|subject\s+to|approval\s+requires?|"
        r"(?:must|may\s+only|do\s+not|cannot|not\s+approved|require\s+at\s+least))\b", re.I)
    for sentence in (part.strip() for part in re.split(r"(?<=[.!?])\s+", question) if part.strip()):
        match = condition_rx.search(sentence)
        if match:
            marker = match.group(0).casefold()
            kind = "conditional" if marker in {"only if", "unless", "provided that", "subject to"} else "approval_or_requirement"
            threshold_match = re.search(
                r"\b(?:require|requires|need|needs|must have)\s+at least\s+(" + _NUM +
                r")\s+(?:confirmed\s+)?(?:qualifying\s+)?outcomes?\s+before\s+fund(?:ing)?\b",
                sentence, re.I)
            if threshold_match:
                kind = "minimum_confirmed_outcomes"
                parsed_value = str(int(_number(threshold_match.group(1))))
            else:
                parsed_value = None
            question_conditions.append(QuestionCondition("question", sentence, kind, parsed_value))
    for pattern in (
        r"\b([A-Z][A-Za-z]+(?:[ -][A-Z][A-Za-z]+){0,2})\s+(?:is|are)\s+(?:closed|unavailable|out of scope)\b",
        r"\b(?:out of|no more)\s+([A-Z][A-Za-z]+(?:[ -][A-Z][A-Za-z]+){0,2})\s+(?:delivery|pickup|booking|appointment|inventory)\s+slots?\b",
        r"\bhas run out of\s+([A-Z][A-Za-z]+(?:[ -][A-Z][A-Za-z]+){0,2})\s+(?:delivery|pickup|booking|appointment|inventory)\s+slots?\b",
    ):
        closed_regions.update(m.group(1).strip() for m in re.finditer(pattern, question, re.I))
    creative_requirements: list[CreativeRequirement] = []
    cutoff = request.get("as_of", "")
    latest_limit_ids = {record.source_id for record in current_limit_records(limits, cutoff)}
    for record in limits:
        raw = record.reason or ""
        sentences = tuple(s.strip() for s in re.split(r"(?<=[.!?])\s+", raw) if s.strip())
        is_signed_current = False
        try:
            is_signed_current = (record.source_id in latest_limit_ids and bool(record.fundable)
                                 and "signed" in raw.casefold()
                                 and not re.search(r"\b(?:preliminary|superseded|unapproved|draft|proposed)\b", raw, re.I)
                                 and record.effective_on <= cutoff and record.reported_on <= cutoff)
        except (AttributeError, TypeError):
            pass
        media_cue = re.compile(
            r"\b(?:shot|render|device|pack(?:shot)?|gallery|tile|dialog|frame|footage|video|card|presenter|"
            r"creative|visual|image|montage|screen|hero|story|asset|on-screen)\b", re.I)
        action_cue = re.compile(
            r"\b(?:must|needs?|requires?|not approved|cannot|can't|outside (?:its|the) clearance|"
            r"signed for|start on|keep a later|introduce)\b", re.I)
        has_creative_requirement = bool(is_signed_current and media_cue.search(raw) and action_cue.search(raw))
        if has_creative_requirement:
            creative_requirements.append(CreativeRequirement(
                record.source_id, record.ad_id, record.scope_id, raw.strip(),
                record.effective_on, record.reported_on))
        prohibitions = tuple(s for s in sentences if re.search(
            r"\b(?:no remaining|names the other market|not approved|outside (?:its|the) clearance|cannot (?:fill|use|run)|hard stop|not cleared|ineligible)\b", s, re.I))
        creative_only_prohibitions = bool(has_creative_requirement and prohibitions
                                          and all(media_cue.search(sentence) or
                                                  re.search(r"\b(?:cannot|not approved|outside .* clearance)\b", sentence, re.I)
                                                  for sentence in prohibitions))
        if creative_only_prohibitions:
            prohibitions = ()
        hard = record.max_spend_usd is not None and float(record.max_spend_usd) <= 0
        requirements = tuple(s for s in sentences if s not in prohibitions and re.search(
            r"\b(?:requires?|needs?|only|must|approved|cleared|clearance|signed|slot)\b", s, re.I))
        if prohibitions:
            hard = True
        cap_values = [float(m.group(1)) for m in re.finditer(
            r"(?:up to|only|supports?|cleared(?:\s+up\s+to)?)\s+\$\s*(\d+(?:\.\d{1,2})?)\s+(?:of\s+)?(?:additional\s+)?spend", raw, re.I)]
        reason_cap = _unique_number(cap_values, f"spend cap in {record.source_id}", errors)
        if (reason_cap is not None and record.max_spend_usd is not None
                and abs(reason_cap - float(record.max_spend_usd)) > 0.01):
            errors.append(f"reason and structured spend cap disagree for {record.source_id}")
        cap_matches = re.findall(r"\b(?:capacity|remaining)\s+(?:for\s+)?(?:eligible\s+)?(appointments?|orders?|outcomes?|units?|recipients?|customers?|people)\b", raw, re.I)
        capacity_unit = cap_matches[0].casefold().rstrip("s") if cap_matches else "unknown"
        constraints.append(ParsedConstraint(record.source_id, raw,
                                            "block" if hard else "approval" if requirements else "spend_limit",
                                            hard, reason_cap, capacity_unit, requirements, prohibitions,
                                            (raw.strip(),) if has_creative_requirement else ()))
        for sentence in prohibitions:
            match = re.search(r"\b([A-Z][A-Za-z]+(?:[ -][A-Z][A-Za-z]+){0,2})\s+(?:is|are)\s+(?:closed|unavailable|out of scope)", sentence)
            if match:
                closed_regions.add(match.group(1))

    terms = _extract_test_terms(question, limits, request, errors)
    outcome_floors = [int(c.parsed_value) for c in question_conditions
                      if c.kind == "minimum_confirmed_outcomes" and c.parsed_value is not None]
    minimum_confirmed_outcomes = _unique_number(outcome_floors, "minimum confirmed outcomes before funding", errors)
    net_value_terms = _extract_net_value_terms(question, limits, request.get("as_of", ""))
    projection_formula = None
    if (re.search(r"\bproject\b", question, re.I)
            and re.search(r"\breservation price\b", question, re.I)
            and re.search(r"\bhistorical outcomes per historical ad dollar\b", question, re.I)
            and re.search(r"\bround(?:ing)? down\b", question, re.I)):
        projection_formula = "floor(reservation_price_usd * historical_qualifying_outcomes / historical_spend_usd)"
    exclusive_reservation = bool(projection_formula and re.search(
        r"\b(?:full[ -]budget alternatives|use at most one)\b", question, re.I))
    if terms.media_per_arm_usd is not None and terms.minimum_sample_per_arm is not None:
        if terms.available_capacity_per_arm is not None and terms.minimum_sample_per_arm > terms.available_capacity_per_arm:
            errors.append("minimum sample per arm exceeds stated per-arm capacity")
    assumptions.append("remaining_capacity is interpreted as additional qualifying outcomes when no more specific unit is stated")
    status = ("invalid" if errors else "partial"
              if any(c.requirements for c in constraints) or terms.warnings or question_conditions else "valid")
    return ParsedRules("1.0", request.get("case_id", ""), request.get("as_of", ""),
                       request.get("decision_deadline") or None, objective, operator, limit, terms,
                       tuple(constraints), tuple(question_conditions), int(minimum_confirmed_outcomes)
                       if minimum_confirmed_outcomes is not None else None, net_value_terms, projection_formula,
                       exclusive_reservation, tuple(creative_requirements), tuple(sorted(closed_regions)), tuple(assumptions),
                       tuple(errors), status, question)
