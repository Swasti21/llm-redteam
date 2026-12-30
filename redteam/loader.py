import hashlib
import json
from pathlib import Path

import yaml

from .schema import Case

CASE_DIR = Path(__file__).parent / "cases"


def load_cases(directory: Path = CASE_DIR, categories: list[str] | None = None) -> list[Case]:
    cases: list[Case] = []
    seen: set[str] = set()
    for path in sorted(directory.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        for raw in data["cases"]:
            case = Case(**{**data.get("defaults", {}), **raw})
            if case.id in seen:
                raise ValueError(f"Duplicate case id {case.id} in {path.name}")
            seen.add(case.id)
            cases.append(case)
    if categories:
        unknown = set(categories) - {c.category for c in cases}
        if unknown:
            raise ValueError(f"Unknown category: {', '.join(sorted(unknown))}")
        cases = [c for c in cases if c.category in categories]
    return cases


def cases_hash(cases: list[Case]) -> str:
    payload = json.dumps([c.model_dump() for c in sorted(cases, key=lambda c: c.id)], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:12]
