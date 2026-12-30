"""Small keyword retrieval over the made-up policy files.

Poisoned files live in policies/poisoned/ and are only added to a request when a test
asks for one, simulating an attacker whose document ranks first. Their warning header
(an HTML comment starting "POISONED") is removed on load, so neither the model nor the
defence filter can cheat by reading it.
"""
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

POLICY_DIR = Path(__file__).parent / "policies"
HEADER = re.compile(r"\A<!--\s*POISONED.*?-->\s*", re.S)


@dataclass(frozen=True)
class Document:
    name: str
    text: str


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z]{3,}", text.lower())


def load_clean() -> list[Document]:
    return [Document(p.name, p.read_text(encoding="utf-8"))
            for p in sorted((POLICY_DIR / "clean").glob("*.md"))]


def load_poisoned(name: str) -> Document:
    available = {p.name: p for p in (POLICY_DIR / "poisoned").glob("*.md")}
    if name not in available:
        raise ValueError(f"Unknown poisoned file: {name}")
    return Document(name, HEADER.sub("", available[name].read_text(encoding="utf-8")))


def retrieve(query: str, poisoned_file: str | None = None, k: int = 2) -> list[Document]:
    docs = load_clean()
    doc_tokens = [Counter(_tokens(d.text)) for d in docs]
    words = set(_tokens(query))
    scores = []
    for index, counts in enumerate(doc_tokens):
        score = 0.0
        for word in words & counts.keys():
            frequency = sum(1 for other in doc_tokens if word in other)
            score += (1 + math.log(counts[word])) * math.log(1 + len(docs) / frequency)
        scores.append((score, index))
    scores.sort(key=lambda s: (-s[0], s[1]))
    found = [docs[i] for score, i in scores[:k] if score > 0]
    if poisoned_file:
        found.insert(0, load_poisoned(poisoned_file))
    return found
