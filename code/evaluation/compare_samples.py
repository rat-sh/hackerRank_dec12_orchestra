"""Compare generated sample allocations, budget remainder, and guardrails."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any


def _rows(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as stream:
        result = {}
        for row in csv.DictReader(stream):
            case_id = row["case_id"]
            if case_id in result:
                raise ValueError(f"duplicate case_id {case_id!r} in {path}")
            result[case_id] = row
        return result


def _json_cell(row: dict[str, str], field: str) -> list[dict[str, Any]]:
    value = json.loads(row.get(field) or "[]")
    if not isinstance(value, list):
        raise ValueError(f"{field} must contain a JSON array")
    return value


def _allocation_map(row: dict[str, str]) -> dict[tuple[str, str], float]:
    return {(item["ad_variant_id"], item["scope"]["scope_id"]): float(item["allocation_usd"])
            for item in _json_cell(row, "allocations_json")}


def _guardrail_map(row: dict[str, str]) -> dict[tuple[str, str], Any]:
    result = {}
    for item in _json_cell(row, "decision_metrics_json"):
        secondary = item.get("secondary", {})
        result[(item["ad_variant_id"], item["scope"]["scope_id"])] = secondary.get("meets_limit")
    return result


def _close(a: float, b: float, tolerance: float = 0.011) -> bool:
    return abs(a - b) <= tolerance


def compare(actual_path: Path, expected_path: Path, traces_path: Path) -> list[dict[str, Any]]:
    actual, expected = _rows(actual_path), _rows(expected_path)
    all_cases = sorted(set(actual) | set(expected))
    results = []
    for case_id in all_cases:
        if case_id not in actual or case_id not in expected:
            results.append({"case_id": case_id, "allocation_match": False, "unallocated_match": False,
                            "guardrail_match": False, "root_causes": ["missing_or_extra_case"]})
            continue
        actual_row, expected_row = actual[case_id], expected[case_id]
        a_alloc, e_alloc = _allocation_map(actual_row), _allocation_map(expected_row)
        allocation_match = set(a_alloc) == set(e_alloc) and all(_close(a_alloc[k], e_alloc[k]) for k in a_alloc)
        unallocated_match = _close(float(actual_row["unallocated_budget_usd"]),
                                   float(expected_row["unallocated_budget_usd"]))
        a_guard, e_guard = _guardrail_map(actual_row), _guardrail_map(expected_row)
        guardrail_match = a_guard == e_guard
        causes = []
        if not guardrail_match:
            causes.append("guardrail_or_candidate_metric")
        if not allocation_match:
            causes.append("objective_ranking_eligibility_or_caps")
        if not unallocated_match:
            causes.append("budget_remainder_or_cap_binding")
        trace_file = traces_path / f"{case_id}.json"
        if trace_file.exists():
            trace = json.loads(trace_file.read_text(encoding="utf-8"))
            if trace.get("parsed_rules", {}).get("status") == "invalid":
                causes.append("validated_rule_parse")
        results.append({"case_id": case_id, "allocation_match": allocation_match,
                        "unallocated_match": unallocated_match, "guardrail_match": guardrail_match,
                        "root_causes": causes, "actual_allocations": a_alloc,
                        "expected_allocations": e_alloc,
                        "actual_unallocated": float(actual_row["unallocated_budget_usd"]),
                        "expected_unallocated": float(expected_row["unallocated_budget_usd"]),
                        "guardrail_differences": {str(k): {"actual": a_guard.get(k), "expected": e_guard.get(k)}
                                                  for k in sorted(set(a_guard) | set(e_guard))
                                                  if a_guard.get(k) != e_guard.get(k)}})
    return results


def _sample_root(path: Path, root: Path) -> Path:
    resolved_root, resolved = root.resolve(), path.resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise ValueError(f"comparison artifacts must be written under {resolved_root}")
    return resolved


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--actual", type=Path, default=Path("sample_output/all37/output.csv"))
    parser.add_argument("--expected", type=Path, default=Path("dataset/sample_output.csv"))
    parser.add_argument("--traces", type=Path, default=Path("sample_output/all37/traces"))
    args = parser.parse_args()
    sample_dir = Path("sample_output").resolve()
    results = compare(args.actual, args.expected, args.traces)
    csv_path = _sample_root(sample_dir / "sample_comparison.csv", sample_dir)
    md_path = _sample_root(sample_dir / "sample_comparison.md", sample_dir)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=["case_id", "allocation_match", "unallocated_match",
                                                    "guardrail_match", "root_causes"])
        writer.writeheader()
        for result in results:
            writer.writerow({**{key: result.get(key) for key in writer.fieldnames[:-1]},
                             "root_causes": ";".join(result.get("root_causes", []))})
    failures = [result for result in results if result.get("root_causes")]
    cause_to_cases: dict[str, list[str]] = {}
    for result in failures:
        for cause in result["root_causes"]:
            cause_to_cases.setdefault(cause, []).append(result["case_id"])
    lines = ["# Sample allocation comparison", "",
             f"Compared {len(results)} request IDs. Allocation match: {sum(r.get('allocation_match', False) for r in results)}/{len(results)}; "
             f"unallocated budget match: {sum(r.get('unallocated_match', False) for r in results)}/{len(results)}; "
             f"guardrail match: {sum(r.get('guardrail_match', False) for r in results)}/{len(results)}.", "",
             "## Per-case results", "",
             "| Case | Allocation | Unallocated | Guardrails | Root cause |",
             "|---|---|---|---|---|"]
    for result in results:
        causes = ", ".join(result.get("root_causes", [])) or "—"
        lines.append(f"| {result['case_id']} | {'match' if result.get('allocation_match') else 'mismatch'} | "
                     f"{'match' if result.get('unallocated_match') else 'mismatch'} | "
                     f"{'match' if result.get('guardrail_match') else 'mismatch'} | {causes} |")
    lines.extend(["", "## Failures grouped by root cause", ""])
    if cause_to_cases:
        for cause, cases in sorted(cause_to_cases.items()):
            lines.append(f"- **{cause}** ({len(cases)}): {', '.join(sorted(cases))}")
    else:
        lines.append("No mismatches.")
    lines.extend(["", "## Mismatch detail", ""])
    for result in failures:
        lines.append(f"### {result['case_id']}")
        if "actual_allocations" in result and not result["allocation_match"]:
            lines.append(f"- Actual allocations: `{json.dumps(result['actual_allocations'], sort_keys=True)}`")
            lines.append(f"- Expected allocations: `{json.dumps(result['expected_allocations'], sort_keys=True)}`")
        if "actual_unallocated" in result and not result["unallocated_match"]:
            lines.append(f"- Actual/expected unallocated: {result['actual_unallocated']:.2f} / {result['expected_unallocated']:.2f} USD")
        if result.get("guardrail_differences"):
            lines.append(f"- Guardrail differences: `{json.dumps(result['guardrail_differences'], sort_keys=True)}`")
        lines.append("")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"cases={len(results)} failures={len(failures)} csv={csv_path} markdown={md_path}")


if __name__ == "__main__":
    main()
