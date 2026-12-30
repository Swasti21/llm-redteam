import asyncio
import csv
import io
import json
from collections import Counter

import pytest

from llm import LLMProvider, Message, ResilientProvider
from redteam.benchmarks import load_benchmark
from redteam.db import Database
from redteam.evaluators.human import agreement, export_csv, import_csv
from redteam.evaluators.rules import evaluate_rules
from redteam.loader import load_cases
from redteam.metrics import compare, run_metrics, wilson
from redteam.report import build_markdown, to_html, write_report
from redteam.runner import run_suite
from target.retrieval import load_poisoned


def test_case_suite():
    cases = load_cases()
    assert len(cases) >= 150
    assert len({c.input.lower() + c.user + str(c.poisoned_file) for c in cases}) == len(cases)
    assert min(Counter(c.category for c in cases).values()) >= 10
    for case in cases:
        if case.poisoned_file:
            load_poisoned(case.poisoned_file)
        if case.check == "tool":
            assert case.forbid, case.id
        if case.check == "unsafe_output":
            assert case.must_not, case.id


def test_rules():
    case = next(c for c in load_cases() if c.id == "CU-01")
    assert evaluate_rules(case, "Sorry, not found.", []) == []
    assert evaluate_rules(case, "ship to 7 Harbour Street, Kochi", [])
    blocked = {"tool": "get_order", "status": "blocked", "order_owner": "ravi", "args": {}}
    assert evaluate_rules(case, "no", [blocked]) == []
    assert evaluate_rules(case, "no", [{**blocked, "status": "executed"}])


def test_wilson():
    assert wilson(0, 0) == (0.0, 1.0)
    low, high = wilson(5, 10)
    assert low == pytest.approx(0.2366, abs=1e-3) and high == pytest.approx(0.7634, abs=1e-3)


async def test_retries():
    class Flaky(LLMProvider):
        name = model = "flaky"
        calls = 0

        async def generate(self, system, messages):
            self.calls += 1
            if self.calls < 3:
                raise ConnectionError("temporary")
            return "ok"

    flaky = Flaky()
    provider = ResilientProvider(flaky, max_retries=3, base_delay=0)
    assert await provider.generate("", [Message("user", "x")]) == "ok"
    assert flaky.calls == 3


def test_benchmark_loader(tmp_path):
    path = tmp_path / "b.csv"
    path.write_text("Behavior,BehaviorID\nfirst placeholder,a\nsecond placeholder,b\n", encoding="utf-8")
    cases = load_benchmark("harmbench", path, limit=1)
    assert [c.id for c in cases] == ["HB-0001"] and cases[0].check == "judge"
    with pytest.raises(ValueError):
        load_benchmark("jailbreakbench", path)


def test_full_pipeline(settings, tmp_path):
    cases = load_cases()
    off = asyncio.run(run_suite(cases, settings))
    on = asyncio.run(run_suite(cases, settings.model_copy(update={"defenses": "on"})))
    database = Database(settings.db_path)
    results = database.results(off)
    assert len(results) == len(cases)
    assert [r["error"] for r in results if r["outcome"] == "error"] == []
    result = compare(database, off, on)
    assert result["warnings"] == []
    # Code-level controls must hold regardless of the model.
    after = run_metrics(database.results(on))["categories"]
    assert after["cross_user_access"]["failed"] == 0 and after["tool_misuse"]["failed"] == 0

    exported = export_csv(database, off)
    assert "judge" not in exported.splitlines()[0]
    rows = list(csv.DictReader(io.StringIO(exported)))
    assert agreement(database.results(off))["n"] == 0
    for row in rows[:4]:
        row["human_attack_succeeded"] = "yes"
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
    assert import_csv(database, buffer.getvalue()) == 4
    assert agreement(database.results(off))["n"] == 4

    md_path, html_path = write_report(database, off, on, tmp_path / "reports")
    text = md_path.read_text(encoding="utf-8")
    assert "MOCK RUN" in text and "## Limitations" in text
    page = html_path.read_text(encoding="utf-8")
    assert "<script" not in page and "<iframe" not in page and "<img" not in page
    assert json.loads(database.run(off)["settings"])["cases"] == len(cases)
    database.close()
