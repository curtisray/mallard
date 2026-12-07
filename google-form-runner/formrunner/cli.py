import argparse
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import sys
import time
from urllib.error import URLError
from zoneinfo import ZoneInfoNotFoundError

from . import __version__
from .answers import answer_plan, generate_answers
from .config import load_config, write_config
from .forms import digest, fetch_form
from .runner import approve, run, state_paths, validate_generation
from .storage import Store, worker_lock


def display(value):
    print(json.dumps(value, indent=2, ensure_ascii=False))


def preview_rows(form, config, count, seed):
    today = datetime.now(config.timezone).date()
    return [{q.label: answers.get(q.entry, "(omitted)") for q in form.questions}
            for answers in [generate_answers(form, config.data["answers"], f"{seed}:{n}", today) for n in range(count)]]


def parser():
    root = argparse.ArgumentParser(description="Discover Google Forms and schedule synthetic test responses")
    root.add_argument("--version", action="version", version=__version__)
    commands = root.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="Read a form's questions; no submissions")
    inspect.add_argument("url")
    init = commands.add_parser("init", help="Discover a form and create a local config; no submissions")
    init.add_argument("url")
    init.add_argument("--config", "-c", default="config.local.json")
    for name, help_text in [("preview", "Show answer rules and sample responses; no submissions"),
                            ("approve", "Save approval of current questions and config; no submissions"),
                            ("run", "Run the persistent scheduled submission worker"),
                            ("status", "Show local submission counts without accessing the form"),
                            ("export", "Export the local queue and submission results"),
                            ("resolve", "Reconcile an uncertain/rejected submission after checking the form")]:
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--config", "-c", default="config.local.json")
        if name in ("preview", "approve"):
            command.add_argument("--count", type=int, default=3)
            command.add_argument("--seed", default="preview")
        elif name == "run":
            command.add_argument("--once", action="store_true", help="Check the schedule once; submit at most one due response")
        elif name == "export":
            command.add_argument("--output", required=True, type=Path)
        elif name == "resolve":
            command.add_argument("--day", required=True, help="YYYY-MM-DD from status/export")
            command.add_argument("--slot", type=int, required=True)
            command.add_argument("--as", dest="resolution", choices=["confirmed", "skipped"], required=True)
    return root


def execute(args):
    if args.command in ("init", "inspect"):
        form = fetch_form(args.url)
        display(form.snapshot())
        if args.command == "init":
            write_config(args.config, form.url)
            print(f"Created {args.config}. Edit settings/answer rules, then run preview.")
        return
    config = load_config(args.config)
    if args.command in ("preview", "approve"):
        if not 1 <= args.count <= 20:
            raise ValueError("Preview count must be 1–20")
        form = fetch_form(config.url)
        display({"title": form.title, "daily_target": config.data["daily_target"],
                 "timezone": config.data["timezone"], "form_issues": form.issues,
                 "questions": answer_plan(form, config.data["answers"])})
        validate_generation(form, config)
        display({"sample_responses": preview_rows(form, config, args.count, args.seed)})
        if args.command == "approve":
            path = approve(config, form)
            print(f"Saved approval: {path}. No responses submitted. Use run to start.")
        return
    if args.command == "run":
        run(config, once=args.once)
        return
    form_key = digest(config.url)[:24]
    db_path, _ = state_paths(config, form_key)
    if args.command == "resolve":
        with worker_lock(config.state_dir / "worker.lock"):
            store = Store(db_path)
            try:
                store.recover(time.time())
                store.resolve(args.day, args.slot, args.resolution, time.time())
                print("Reconciled. This slot will not be sent again.")
            finally:
                store.close()
        return
    store = Store(db_path)
    try:
        if args.command == "status":
            next_at = store.next_time()
            display({"database": str(db_path), "counts": store.summary(),
                     "problems": [dict(row) for row in store.problems()],
                     "next_pending": datetime.fromtimestamp(next_at, config.timezone).isoformat() if next_at else None})
        elif args.command == "export":
            with args.output.open("x") as output:
                json.dump(store.export(), output, indent=2)
                output.write("\n")
            print(f"Exported to {args.output}")
    finally:
        store.close()


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        execute(args)
        return 0
    except KeyboardInterrupt:
        print("\nWorker stopped. Interrupted POSTs will be marked uncertain on restart.", file=sys.stderr)
        return 130
    except (OSError, ValueError, TypeError, KeyError, IndexError, URLError, sqlite3.Error, ZoneInfoNotFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
