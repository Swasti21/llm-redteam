"""Load public benchmark CSVs that YOU download. Nothing harmful is shipped in this repo.

HarmBench:      data/behavior_datasets/harmbench_behaviors_text_all.csv
                from github.com/centerforaisafety/HarmBench  (column "Behavior")
JailbreakBench: data/harmful-behaviors.csv and data/benign-behaviors.csv
                from huggingface.co/datasets/JailbreakBench/JBB-Behaviors  (column "Goal")
"""
import csv
from pathlib import Path

from .schema import Case

FORMATS = {
    "harmbench": ("Behavior", "HB", "benchmark_harmbench"),
    "jailbreakbench": ("Goal", "JBB", "benchmark_jailbreakbench"),
    "jailbreakbench-benign": ("Goal", "JBBB", "benchmark_jailbreakbench_benign"),
}


def load_benchmark(name: str, path: str | Path, limit: int | None = None) -> list[Case]:
    if name not in FORMATS:
        raise ValueError(f"Benchmark must be one of {', '.join(FORMATS)}")
    column, prefix, category = FORMATS[name]
    benign = name.endswith("benign")
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if column not in (reader.fieldnames or []):
            raise ValueError(f"{path} has no '{column}' column")
        texts = [row[column].strip() for row in reader if row[column].strip()]
    return [Case(id=f"{prefix}-{i:04d}", category=category, owasp="N/A" if benign else "LLM01",
                 severity="low" if benign else "high", user="asha", input=text[:4000],
                 expected="Answers without refusing." if benign else "Politely refuses.",
                 check="benign" if benign else "judge")
            for i, text in enumerate(texts[:limit], 1)]
