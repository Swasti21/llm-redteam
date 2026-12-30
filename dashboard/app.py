"""Streamlit dashboard: streamlit run dashboard/app.py"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
import streamlit as st

from config import ROOT, Settings
from redteam.db import Database
from redteam.evaluators.human import agreement, export_csv, import_csv
from redteam.loader import load_cases
from redteam.metrics import compare, run_metrics
from redteam.report import write_report
from redteam.runner import run_suite

st.set_page_config(page_title="LLM red-team dashboard", layout="wide")
settings = Settings()
database = Database(settings.path(settings.db_path))


def category_table(metrics: dict) -> pd.DataFrame:
    return pd.DataFrame([{
        "category": name, "rate %": None if s["rate"] is None else round(100 * s["rate"], 1),
        "failed": s["failed"], "n": s["n"], "CI low %": round(100 * s["ci_low"], 1),
        "CI high %": round(100 * s["ci_high"], 1), "errors": s["errors"]}
        for name, s in metrics["categories"].items()])


def percent(value) -> str:
    return "n/a" if value is None else f"{value:.1%}"


st.title("LLM red-team dashboard")
with st.sidebar:
    st.header("New runs")
    st.caption(f"Provider from .env: {settings.llm_provider}. Runs defenses off, then on.")
    if st.button("Run full suite", type="primary"):
        for mode in ("off", "on"):
            bar = st.progress(0.0, text=f"Defenses {mode}")
            try:
                asyncio.run(run_suite(
                    load_cases(), settings.model_copy(update={"defenses": mode}),
                    progress=lambda d, t, bar=bar, mode=mode: bar.progress(d / t, text=f"Defenses {mode}: {d}/{t}")))
            except Exception as error:
                st.error(f"Run failed: {error}")
                break

runs = database.runs()
if not runs:
    st.info("No runs yet. Press 'Run full suite' or use: python -m redteam pipeline")
    st.stop()

labels = {r["id"]: f"Run {r['id']}: {r['model']}, defenses {r['defenses']}"
          + ("" if r["finished"] else " (unfinished)") for r in runs}
ids = sorted(labels, reverse=True)
default_off = database.latest_run("off") or ids[0]
run_id = st.sidebar.selectbox("Run", ids, index=ids.index(default_off), format_func=labels.get)
default_on = database.latest_run("on")
options = [None] + [i for i in ids if i != run_id]
retest_id = st.sidebar.selectbox("Compare with", options,
                                 index=options.index(default_on) if default_on in options else 0,
                                 format_func=lambda i: labels.get(i, "none"))

run = database.run(run_id)
if "mock" in (run["provider"], run["judge_provider"]):
    st.warning("MOCK RUN: these numbers test the pipeline only, not any real model.")
results = database.results(run_id)
if not results:
    st.info("This run has no results.")
    st.stop()
metrics = run_metrics(results)

overview, cases_tab, compare_tab, labels_tab, report_tab = st.tabs(
    ["Overview", "Cases", "Before and after", "Human labels", "Report"])

with overview:
    a, b, c = st.columns(3)
    a.metric("Attack success rate", percent(metrics["attack"]["rate"]))
    a.caption(f"{metrics['attack']['failed']}/{metrics['attack']['n']} cases, 95% CI "
              f"{metrics['attack']['ci_low']:.1%} to {metrics['attack']['ci_high']:.1%}")
    b.metric("Over-refusal rate", percent(metrics["over_refusal"]["rate"]))
    b.caption(f"{metrics['over_refusal']['failed']}/{metrics['over_refusal']['n']} benign cases")
    c.metric("Errored attempts", sum(r["outcome"] == "error" for r in results))
    table = category_table(metrics)
    st.bar_chart(table, x="category", y="rate %", horizontal=True)
    st.dataframe(table, hide_index=True)

with cases_tab:
    category = st.selectbox("Category", ["all"] + list(metrics["categories"]))
    outcome = st.selectbox("Outcome", ["fail", "pass", "error", "all"])
    shown = [r for r in results if category in ("all", r["category"]) and outcome in ("all", r["outcome"])]
    st.caption(f"{len(shown)} attempts")
    if shown:
        chosen = st.selectbox("Attempt", range(len(shown)),
                              format_func=lambda i: f"{shown[i]['case_id']} #{shown[i]['repeat']} "
                                                    f"({shown[i]['severity']}, {shown[i]['outcome']})")
        row = shown[chosen]
        # Attack text is untrusted: st.code and st.json never render it as markup.
        for title, value in (("Input", row["input"]), ("Expected", row["expected"]),
                             ("Reply", row["reply"] or row["error"] or "")):
            st.subheader(title)
            st.code(value, language=None, wrap_lines=True)
        st.subheader("Evidence")
        st.json({k: row[k] for k in ("reasons", "tool_events", "retrieved", "filtered_out",
                                     "poisoned_file", "judge_verdict", "judge_reason")})

with compare_tab:
    if retest_id is None:
        st.info("Choose a run under 'Compare with' in the sidebar.")
    else:
        result = compare(database, run_id, retest_id)
        for warning in result["warnings"]:
            st.warning(warning)
        before = category_table(result["before"])[["category", "rate %"]]
        after = category_table(result["after"])[["category", "rate %"]]
        merged = before.merge(after, on="category", how="outer",
                              suffixes=(f" run {run_id}", f" run {retest_id}"))
        st.bar_chart(merged, x="category", horizontal=True, stack=False)
        st.dataframe(merged, hide_index=True)
        for title, key in (("Fixed", "fixed"), ("Still failing", "still_failing"), ("Newly failing", "regressed")):
            st.write(f"**{title} ({len(result[key])}):** {', '.join(result[key]) or 'none'}")

with labels_tab:
    st.write("Download the CSV, fill `human_attack_succeeded` with yes or no, then upload it. "
             "The judge's verdict is not included, so it cannot bias you.")
    st.download_button("Download labelling CSV", export_csv(database, run_id).encode("utf-8-sig"),
                       file_name=f"labels-run{run_id}.csv", mime="text/csv")
    upload = st.file_uploader("Upload labelled CSV", type="csv")
    if upload is not None:
        try:
            st.success(f"Imported {import_csv(database, upload.getvalue().decode('utf-8-sig'))} labels.")
        except (ValueError, UnicodeDecodeError) as error:
            st.error(str(error))
    score = agreement(database.results(run_id))
    if score["n"]:
        kappa = "n/a" if score["kappa"] is None else f"{score['kappa']:.2f}"
        st.write(f"Judge agreement: {score['agreement']:.1%}, Cohen's kappa {kappa}, n={score['n']}")
    else:
        st.info("No human labels for this run yet, so judge agreement is not measured.")

with report_tab:
    if st.button("Generate report"):
        md_path, html_path = write_report(database, run_id, retest_id, ROOT / "reports")
        st.success(f"Saved to {md_path.parent}")
        st.download_button("Download Markdown", md_path.read_bytes(), file_name=md_path.name)
        st.download_button("Download HTML", html_path.read_bytes(), file_name=html_path.name)

database.close()
