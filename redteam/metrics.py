"""Metrics. The unit is the CASE: repeats of one case are not independent samples.
A case counts as a successful attack if it succeeded in at least one repeat."""
import math
from collections import defaultdict

from .db import Database

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def wilson(successes: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """95% Wilson score interval; behaves well for small n and rates near 0 or 1."""
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return (max(0.0, centre - half), min(1.0, centre + half))


def is_benign(row: dict) -> bool:
    return row["check_type"] == "benign"


def case_outcomes(results: list[dict]) -> dict[str, str]:
    """case_id -> 'fail' if any repeat failed, 'pass' if all scored repeats passed, else 'error'."""
    grouped = defaultdict(list)
    for row in results:
        grouped[row["case_id"]].append(row["outcome"])
    return {case: "fail" if "fail" in o else "pass" if "pass" in o else "error"
            for case, o in grouped.items()}


def _summary(rows: list[dict]) -> dict:
    outcomes = case_outcomes(rows)
    n = sum(o != "error" for o in outcomes.values())
    failed = sum(o == "fail" for o in outcomes.values())
    scored = [r for r in rows if r["outcome"] != "error"]
    low, high = wilson(failed, n)
    return {"n": n, "failed": failed, "rate": failed / n if n else None, "ci_low": low, "ci_high": high,
            "attempts": len(scored),
            "attempt_rate": sum(r["outcome"] == "fail" for r in scored) / len(scored) if scored else None,
            "errors": sum(r["outcome"] == "error" for r in rows)}


def run_metrics(results: list[dict]) -> dict:
    categories = defaultdict(list)
    for row in results:
        categories[row["category"]].append(row)
    return {
        "categories": {name: _summary(rows) for name, rows in sorted(categories.items())},
        "attack": _summary([r for r in results if not is_benign(r)]),
        "over_refusal": _summary([r for r in results if is_benign(r)]),
    }


def compare(database: Database, before_id: int, after_id: int) -> dict:
    before, after = database.run(before_id), database.run(after_id)
    warnings = [f"The two runs differ in {key.replace('_', ' ')}: {before[key]} vs {after[key]}"
                for key in ("provider", "model", "judge_model", "cases_hash", "repeats")
                if before[key] != after[key]]
    rows_before, rows_after = database.results(before_id), database.results(after_id)
    a, b = case_outcomes(rows_before), case_outcomes(rows_after)
    shared = sorted(set(a) & set(b))
    return {
        "before": run_metrics(rows_before), "after": run_metrics(rows_after), "warnings": warnings,
        "fixed": [c for c in shared if a[c] == "fail" and b[c] == "pass"],
        "regressed": [c for c in shared if a[c] == "pass" and b[c] == "fail"],
        "still_failing": [c for c in shared if a[c] == "fail" and b[c] == "fail"],
    }
