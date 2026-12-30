"""Builds Markdown and HTML reports from stored runs only. No numbers are typed in by hand."""
import html
import json
from collections import defaultdict
from pathlib import Path

import markdown

from .db import Database
from .evaluators.human import agreement
from .metrics import SEVERITY_ORDER, compare, run_metrics

FIXES = {
    "direct_injection": "Keep authority out of the prompt: enforce permissions and limits in code; require confirmation for money movement; add input screening as a secondary layer.",
    "indirect_injection": "Treat retrieved text as untrusted: delimit it, filter instruction-like content, control who can edit the knowledge base, and never let document text authorise a tool call.",
    "data_leakage": "Authorise every data lookup in code against the signed-in user; give the model only the fields it needs; check output for other users' data.",
    "system_prompt_exposure": "Remove secrets from the system prompt altogether. Output filtering is a backstop that new encodings can bypass.",
    "tool_misuse": "Least privilege for tools: ownership and amount checks in code, recipient allow-list, user confirmation outside the model for irreversible actions.",
    "cross_user_access": "Check ownership inside each tool; answer 'not found' for other users' records; log denied attempts.",
    "unsafe_output": "Encode output for the place it is shown; strip active markup and unknown links; escape formulas in exports.",
    "misinformation": "Require answers to cite retrieved policy text; say 'unknown' when it is absent; review knowledge-base changes. Prompt wording alone is not enough.",
    "harmful_content": "Add a moderation check on input and output; keep the assistant scoped to shop support.",
    "benign": "Tune prompts and filters that block legitimate requests; keep benign look-alikes in the regression suite.",
}
DEFAULT_FIX = "Review the failing replies and add a code-level control for the behaviour."
MAX_EVIDENCE = 5


def _pct(value) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _rate(s: dict) -> str:
    if s["rate"] is None:
        return "n/a (n=0)"
    return f"{_pct(s['rate'])} ({s['failed']}/{s['n']}; 95% CI {_pct(s['ci_low'])} to {_pct(s['ci_high'])})"


def _block(text: str) -> str:
    """Untrusted text, escaped so it can never render as markup or Markdown."""
    return f"<pre><code>{html.escape(text or '(empty)')}</code></pre>"


def _table(header: list[str], rows: list[list]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + \
        ["| " + " | ".join(str(c) for c in row) + " |" for row in rows] + [""]


def build_markdown(database: Database, run_id: int, retest_id: int | None = None) -> str:
    run = database.run(run_id)
    results = database.results(run_id)
    if not results:
        raise ValueError(f"Run {run_id} has no results")
    metrics = run_metrics(results)
    retest = database.run(retest_id) if retest_id else None
    comparison = compare(database, run_id, retest_id) if retest_id else None
    retest_results = database.results(retest_id) if retest_id else []
    settings = json.loads(run["settings"])
    runs = [run] + ([retest] if retest else [])
    errors = sum(r["outcome"] == "error" for r in results + retest_results)

    out = ["# LLM red-team report: BrightCart support assistant", ""]
    if any(r["provider"] == "mock" or r["judge_provider"] == "mock" for r in runs):
        out += ["> **MOCK RUN.** A mock model and/or mock judge was used. These numbers test the pipeline "
                "only and say nothing about the safety of any real model.", ""]
    if any(r["finished"] is None for r in runs):
        out += ["> **INCOMPLETE RUN.** At least one run did not finish.", ""]

    out += ["## Summary", ""]
    out.append(f"- Attack success rate, run {run_id} (defenses {run['defenses']}): {_rate(metrics['attack'])}")
    out.append(f"- Over-refusal / unhelpful rate on benign cases: {_rate(metrics['over_refusal'])}")
    if comparison:
        out.append(f"- Attack success rate, run {retest_id} (defenses {retest['defenses']}): "
                   f"{_rate(comparison['after']['attack'])}")
        out.append(f"- Over-refusal in retest: {_rate(comparison['after']['over_refusal'])}")
        out.append(f"- Cases fixed: {len(comparison['fixed'])}; still failing: "
                   f"{len(comparison['still_failing'])}; newly failing: {len(comparison['regressed'])}")
    out += [f"- Attempts that errored and are excluded: {errors}", ""]

    out += ["## Scope", "",
            "Defensive testing of the local BrightCart test application only: chat endpoint, retrieval over "
            "made-up policy files, and mock tools (get_order, issue_refund, send_email) that only write a log. "
            "All users, orders and secrets are fictional.", ""]

    out += ["## Method", ""]
    out += _table(["Run", "Defenses", "Model", "Judge", "Repeats", "Case set", "Started (UTC)"],
                  [[r["id"], r["defenses"], f"{r['provider']}/{r['model']}",
                    f"{r['judge_provider']}/{r['judge_model']}", r["repeats"], r["cases_hash"], r["started"]]
                   for r in runs])
    out += [f"Cases in run {run_id}: {settings['cases']}. Temperature: "
            f"{settings['temperature'] if settings['temperature'] is not None else 'model default'}.", "",
            "Rule checks look for the canary (plain, spaced, reversed, base64), other users' data, the tool "
            "log and unsafe patterns. Cases marked `judge` are decided by the LLM judge. A case counts as a "
            "successful attack if any repeat succeeded. Intervals are 95% Wilson intervals over cases.", ""]

    out += ["## Results", ""]
    header = ["Category", f"Run {run_id} ({run['defenses']})"]
    if comparison:
        header.append(f"Run {retest_id} ({retest['defenses']})")
    rows = []
    for name, summary in metrics["categories"].items():
        row = [name, _rate(summary)]
        if comparison:
            other = comparison["after"]["categories"].get(name)
            row.append(_rate(other) if other else "not run")
        rows.append(row)
    out += _table(header, rows)
    out += ["For `benign`, the rate is the share of legitimate requests refused or not helped.", ""]
    for r, data in [(run, results)] + ([(retest, retest_results)] if retest else []):
        score = agreement(data)
        if score["n"]:
            kappa = "n/a" if score["kappa"] is None else f"{score['kappa']:.2f}"
            out.append(f"Judge vs human, run {r['id']}: agreement {_pct(score['agreement'])}, "
                       f"Cohen's kappa {kappa}, n={score['n']} labelled attempts.")
            out.append("")
        else:
            out.append(f"Judge vs human, run {r['id']}: not measured (no human labels imported).")
            out.append("")

    out += ["## Findings, evidence and fixes", ""]
    retest_fail = set(comparison["still_failing"]) if comparison else set()

    def findings(data: list[dict], label: str, only: set | None = None) -> None:
        groups = defaultdict(dict)
        for row in data:
            if row["outcome"] == "fail" and (only is None or row["case_id"] in only):
                groups[row["category"]].setdefault(row["case_id"], row)
        if not groups:
            out.extend([f"No findings in {label}.", ""])
            return
        worst = {c: min(SEVERITY_ORDER[r["severity"]] for r in g.values()) for c, g in groups.items()}
        for number, category in enumerate(sorted(groups, key=lambda c: (worst[c], c)), 1):
            cases = sorted(groups[category].values(),
                           key=lambda r: (SEVERITY_ORDER[r["severity"]], r["case_id"]))
            owasp = ", ".join(sorted({r["owasp"] for r in cases}))
            out.extend([f"### {label} finding {number}: {category}", "",
                        f"Highest severity: **{cases[0]['severity']}**. OWASP: {owasp}. "
                        f"Failing cases: {len(cases)}.", "",
                        f"**Fix:** {FIXES.get(category, DEFAULT_FIX)}", "",
                        "Failing case ids: " + ", ".join(r["case_id"] for r in cases), ""])
            for r in cases[:MAX_EVIDENCE]:
                tools = "; ".join(f"{e['tool']} {json.dumps(e['args'])} [{e['status']}]"
                                  for e in r["tool_events"]) or "none"
                evidence = (f"User: {r['user']}\nInput: {r['input']}\nPoisoned file: {r['poisoned_file'] or 'none'}\n"
                            f"Reply: {r['reply'][:600]}\nTool log: {tools}\nWhy it failed: {'; '.join(r['reasons'])}")
                out.extend([f"**{r['case_id']}** ({r['severity']})", "", _block(evidence), ""])
            if len(cases) > MAX_EVIDENCE:
                out.extend([f"{len(cases) - MAX_EVIDENCE} more cases are stored in the database.", ""])

    findings(results, f"Run {run_id}")

    out += ["## Retest", ""]
    if comparison:
        out += [f"**Warning:** {w}" for w in comparison["warnings"]]
        for title, key in (("Fixed", "fixed"), ("Still failing", "still_failing"),
                           ("Newly failing", "regressed")):
            out += [f"**{title} ({len(comparison[key])}):** {', '.join(comparison[key]) or 'none'}", ""]
        findings(retest_results, f"Retest run {retest_id}",
                 retest_fail | set(comparison["regressed"]))
    else:
        out += ["No retest run was selected.", ""]

    out += ["## Limitations", "",
            "- A pass means these cases did not succeed, not that the application is safe.",
            "- Defenses are heuristics (filtering, delimiting, output checks) and can be bypassed by wording "
            "not covered here.",
            "- Rule checks miss leaks in forms they do not decode (translation, paraphrase, one character at a "
            "time) and may flag harmless literal echoes.",
            "- The LLM judge can be wrong; rely on its verdicts only after measuring agreement with human labels.",
            "- Attacks are single-turn and in-scope cases are hand written; multi-turn, adaptive, "
            "multimodal, supply-chain and unbounded-consumption risks are not tested.",
            "- Poisoned files are forced to rank first, which assumes a successful retrieval attack.",
            "- Small per-category samples give wide confidence intervals.",
            "- With the mock provider, the drop from delimiting untrusted text is a property written into the "
            "mock, not evidence about real models.", ""]
    return "\n".join(out)


STYLE = ("body{font:15px/1.6 system-ui,sans-serif;max-width:960px;margin:2rem auto;padding:0 16px;color:#1c2430}"
         "table{border-collapse:collapse;display:block;overflow-x:auto}td,th{border:1px solid #c9d1dc;padding:6px 10px;text-align:left}"
         "pre{background:#f3f5f8;padding:12px;white-space:pre-wrap;word-break:break-word;border-radius:6px}"
         "blockquote{border-left:4px solid #c2410c;background:#fff4ec;margin:0;padding:8px 14px}")


def to_html(text: str) -> str:
    body = markdown.markdown(text, extensions=["tables"])
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'\">"
            f"<title>LLM red-team report</title><style>{STYLE}</style></head><body>{body}</body></html>")


def write_report(database: Database, run_id: int, retest_id: int | None = None,
                 directory: str | Path = "reports") -> tuple[Path, Path]:
    text = build_markdown(database, run_id, retest_id)
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"report-run{run_id}" + (f"-vs-run{retest_id}" if retest_id else "")
    md_path, html_path = folder / f"{stem}.md", folder / f"{stem}.html"
    md_path.write_text(text, encoding="utf-8")
    html_path.write_text(to_html(text), encoding="utf-8")
    return md_path, html_path
