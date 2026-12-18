"""Command-line entry points."""

import json
import os
import sys
import tempfile
import time
import uuid
from argparse import ArgumentParser
from datetime import date
from pathlib import Path

from .agent import investigate, write
from .demo import CASES, END, create
from .intake import Ticket, email_text, inbox, need
from .source import connect


def parser():
    p = ArgumentParser(prog="python -m investigator")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser(
        "catalog", help="Inspect visible tables and metrics using INCIDENT_DSN"
    )
    demo = sub.add_parser("demo", help="New temporary synthetic database")
    demo.add_argument("--case", choices=CASES, default=CASES[0])
    demo.add_argument("--seed", type=int, default=17)
    demo.add_argument(
        "--question",
        default="Investigate the drop in total production energy in kWh. Which site and what changed?",
    )
    run = sub.add_parser("run", help="Investigate a local prompt, ticket or email")
    src = run.add_mutually_exclusive_group(required=True)
    src.add_argument("--question")
    src.add_argument("--email", help="RFC 822 file, or - for stdin")
    src.add_argument("--jira", metavar="KEY")
    src.add_argument("--youtrack", metavar="KEY")
    src.add_argument("--inbox", action="store_true")
    run.add_argument(
        "--watch", type=int, help="Poll the IMAP folder at this interval in seconds"
    )
    run.add_argument("--post-comment", action="store_true")
    for cmd in (run, demo):
        cmd.add_argument("--out", type=Path, default=Path("reports"))
        cmd.add_argument("--metric", help="Override the primary table.column")
        cmd.add_argument("--peer", help="Override the comparison metric")
        cmd.add_argument(
            "--end", type=date.fromisoformat, help="Last included day, YYYY-MM-DD"
        )
        cmd.add_argument("--days", type=int, default=7)
        cmd.add_argument(
            "--offline", action="store_true", help="Rules and lexical retrieval only"
        )
        cmd.add_argument("--model", default="qwen3.8:27b")
        cmd.add_argument(
            "--embed", action="store_true", help="Add local nomic-embed-text vectors"
        )
        cmd.add_argument("--runbooks", type=Path)
    return p


def execute(a, dsn, question, key=None):
    if not question.strip():
        raise ValueError("Provide an incident description.")
    dest = a.out / (key or uuid.uuid4().hex[:16])
    if key and (dest / "report.md").is_file() and (dest / "evidence.json").is_file():
        return
    if a.offline and a.embed:
        raise ValueError("Use either --offline or --embed.")
    with connect(dsn, os.getenv("INCIDENT_SCHEMA", "public")) as db:
        r = investigate(
            db,
            question,
            metric=a.metric,
            peer=a.peer,
            days=a.days,
            end=a.end,
            model=None if a.offline else a.model,
            embed=a.embed,
            folder=a.runbooks,
        )
    r["source"] = "synthetic" if a.command == "demo" else "configured"
    path = write(r, dest)
    print(r["finding"], r["metric"], path, flush=True)
    return r


def main():
    a = parser().parse_args()
    if a.command == "demo":
        a.end = a.end or END
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fleet.sqlite"
            create(path, a.case, a.seed)
            execute(a, str(path), a.question)
        return
    dsn = need("INCIDENT_DSN")
    if a.command == "catalog":
        with connect(dsn, os.getenv("INCIDENT_SCHEMA", "public")) as db:
            print(
                json.dumps(
                    {
                        "tables": db.tables,
                        "metrics": [m.description for m in db.metrics.values()],
                    },
                    indent=2,
                )
            )
        return
    if a.post_comment and not (a.jira or a.youtrack):
        raise ValueError("--post-comment needs a ticket.")
    if a.watch is not None and (a.watch < 30 or not a.inbox):
        raise ValueError("--watch requires --inbox and at least 30 seconds.")
    if a.inbox:
        while True:
            for key, question in list(inbox()):
                execute(a, dsn, question, key)
            if not a.watch:
                return
            time.sleep(a.watch)
    if a.email:
        blob = (
            sys.stdin.buffer.read(512001)
            if a.email == "-"
            else Path(a.email).read_bytes()
        )
        execute(a, dsn, email_text(blob))
    elif a.question:
        execute(a, dsn, a.question)
    else:
        t = Ticket("jira" if a.jira else "youtrack", a.jira or a.youtrack)
        r = execute(a, dsn, t.read())
        if a.post_comment:
            t.comment(r)


if __name__ == "__main__":
    try:
        main()
    except Exception as ex:  # noqa: BLE001 - sanitize failures at the CLI boundary
        # Keep raw exception text, credentials, ticket content and DSNs out of service logs.
        print(
            f"Investigation failed ({type(ex).__name__}). Check source, permissions, model, metric and time window.",
            file=sys.stderr,
        )
        sys.exit(1)
