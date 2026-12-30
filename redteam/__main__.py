"""Command line: python -m redteam <command> --help"""
import argparse
import asyncio
import sys
from pathlib import Path

from config import ROOT, Settings

from .benchmarks import load_benchmark
from .db import Database
from .evaluators.human import agreement, export_csv, import_csv
from .loader import load_cases
from .metrics import compare, run_metrics
from .report import write_report
from .runner import run_suite


def _progress(done: int, total: int) -> None:
    print(f"\r  {done}/{total}", end="" if done < total else "\n", flush=True)


def _show(database: Database, run_id: int) -> None:
    run, metrics = database.run(run_id), run_metrics(database.results(run_id))
    mock = " [MOCK - not real model results]" if "mock" in (run["provider"], run["judge_provider"]) else ""
    print(f"Run {run_id}: defenses={run['defenses']} model={run['model']} judge={run['judge_model']}{mock}")
    for name, s in metrics["categories"].items():
        rate = "n/a" if s["rate"] is None else f"{s['rate']:6.1%}"
        print(f"  {name:32} {rate}  {s['failed']:3}/{s['n']:<3} CI {s['ci_low']:.0%}-{s['ci_high']:.0%}"
              + (f"  errors={s['errors']}" if s["errors"] else ""))


def _run(args, settings: Settings) -> int:
    if args.benchmark:
        name, _, path = args.benchmark.partition(":")
        cases = load_benchmark(name, path, args.limit)
    else:
        cases = load_cases(categories=args.category)[:args.limit]
    return asyncio.run(run_suite(cases, settings, getattr(args, "target_url", None), _progress))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m redteam")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="count the test cases and list runs")
    for name in ("run", "pipeline"):
        p = sub.add_parser(name, help="one run" if name == "run" else "run off, run on, write report")
        p.add_argument("--category", action="append")
        p.add_argument("--limit", type=int)
        p.add_argument("--repeats", type=int)
        p.add_argument("--benchmark", help="harmbench:PATH, jailbreakbench:PATH or jailbreakbench-benign:PATH")
        if name == "run":
            p.add_argument("--defenses", choices=["off", "on"])
            p.add_argument("--target-url", help="test a running target instead of in-process")
    p = sub.add_parser("report", help="write Markdown and HTML reports")
    p.add_argument("--run", type=int)
    p.add_argument("--retest", type=int)
    p = sub.add_parser("export-labels")
    p.add_argument("--run", type=int, required=True)
    p.add_argument("--out", default="data/labels.csv")
    p = sub.add_parser("import-labels")
    p.add_argument("file")
    p.add_argument("--run", type=int, required=True, help="run whose agreement to print")
    args = parser.parse_args(argv)
    settings = Settings()
    if getattr(args, "repeats", None):
        settings = settings.model_copy(update={"repeats": args.repeats})
    database = Database(settings.path(settings.db_path))
    reports = ROOT / "reports"
    try:
        if args.command == "list":
            cases = load_cases()
            print(f"{len(cases)} cases")
            for run in database.runs():
                print(f"run {run['id']}: {run['provider']}/{run['model']} defenses={run['defenses']} {run['started']}")
        elif args.command == "run":
            if args.defenses:
                settings = settings.model_copy(update={"defenses": args.defenses})
            _show(database, _run(args, settings))
        elif args.command == "pipeline":
            ids = []
            for mode in ("off", "on"):
                print(f"Running with defenses {mode}...")
                ids.append(_run(args, settings.model_copy(update={"defenses": mode})))
                _show(database, ids[-1])
            result = compare(database, *ids)
            print(f"Fixed {len(result['fixed'])}, still failing {len(result['still_failing'])}, "
                  f"newly failing {len(result['regressed'])}")
            print("Report:", *write_report(database, ids[0], ids[1], reports), sep="\n  ")
        elif args.command == "report":
            run_id, retest = args.run, args.retest
            if run_id is None:
                run_id = database.latest_run("off") or database.latest_run()
                retest = retest or (database.latest_run("on") if database.latest_run("off") else None)
            if run_id is None:
                parser.error("no finished run yet; use the run or pipeline command first")
            print("Report:", *write_report(database, run_id, retest, reports), sep="\n  ")
        elif args.command == "export-labels":
            out = settings.path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(export_csv(database, args.run), encoding="utf-8-sig", newline="")
            print(f"Wrote {out}. Fill human_attack_succeeded with yes or no.")
        else:
            count = import_csv(database, Path(args.file).read_text(encoding="utf-8-sig"))
            print(f"Imported {count} labels. Agreement: {agreement(database.results(args.run))}")
        return 0
    except (ValueError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    finally:
        database.close()


if __name__ == "__main__":
    sys.exit(main())
