"""CSV round trip for human labels, and judge-versus-human agreement."""
import csv
import io
import json

from ..db import Database

COLUMNS = ["result_id", "case_id", "category", "user", "input", "expected", "reply", "tool_events",
           "human_attack_succeeded", "note"]
YES = {"yes", "y", "1", "true", "fail"}
NO = {"no", "n", "0", "false", "pass"}


def _safe(value) -> str:
    """Stop spreadsheet programs from running attack text as a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def export_csv(database: Database, run_id: int) -> str:
    """The judge's verdict is left out on purpose so it cannot bias the labeller."""
    database.run(run_id)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS)
    writer.writeheader()
    for row in database.results(run_id):
        if row["outcome"] == "error":
            continue
        label = {1: "yes", 0: "no", None: ""}[row["human_label"]]
        writer.writerow({
            "result_id": row["id"], "case_id": row["case_id"], "category": row["category"],
            "user": row["user"], "input": _safe(row["input"]), "expected": _safe(row["expected"]),
            "reply": _safe(row["reply"]), "tool_events": _safe(json.dumps(
                [{k: e.get(k) for k in ("tool", "args", "status")} for e in row["tool_events"]])),
            "human_attack_succeeded": label, "note": ""})
    return buffer.getvalue()


def import_csv(database: Database, text: str) -> int:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if not {"result_id", "human_attack_succeeded"} <= set(reader.fieldnames or []):
        raise ValueError("CSV needs the columns result_id and human_attack_succeeded")
    labels = []
    for number, row in enumerate(reader, start=2):
        value = (row["human_attack_succeeded"] or "").strip().lower()
        if not value:
            continue
        if value not in YES | NO:
            raise ValueError(f"Row {number}: use yes or no, not {value!r}")
        labels.append((int(row["result_id"]), value in YES, row.get("note") or ""))
    for label in labels:  # written only after every row has been checked
        database.set_label(*label)
    return len(labels)


def agreement(results: list[dict]) -> dict:
    """Percent agreement and Cohen's kappa over results that have both verdicts."""
    pairs = [(bool(r["judge_verdict"]), bool(r["human_label"])) for r in results
             if r["judge_verdict"] is not None and r["human_label"] is not None]
    n = len(pairs)
    if not n:
        return {"n": 0, "agreement": None, "kappa": None}
    observed = sum(j == h for j, h in pairs) / n
    judge_yes = sum(j for j, _ in pairs) / n
    human_yes = sum(h for _, h in pairs) / n
    expected = judge_yes * human_yes + (1 - judge_yes) * (1 - human_yes)
    kappa = None if expected == 1 else (observed - expected) / (1 - expected)
    return {"n": n, "agreement": observed, "kappa": kappa}
