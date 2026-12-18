"""Blind synthetic fault checks. Only the scorer sees injection metadata."""

import json
import tempfile
from pathlib import Path
from time import perf_counter

from investigator.agent import investigate
from investigator.demo import CASES, END, create
from investigator.source import connect


def main():
    outcomes = []
    checks = 0
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(100):
            seed = 51900 + i
            p = Path(tmp) / f"{i}.db"
            answer = create(p, CASES[i % len(CASES)], seed)
            now = perf_counter()
            with connect(str(p)) as db:
                r = investigate(db, "Investigate production energy kWh", end=END)
            duration = round(perf_counter() - now, 4)
            checks += len(r["queries"])
            detail = r["detail"] or {}
            observed = {
                "pattern": r["finding"],
                "plant": detail.get("site"),
                "onset": detail.get("onset"),
            }
            outcomes.append(
                {
                    "seed": seed,
                    "expected": answer,
                    "observed": observed,
                    "seconds": duration,
                }
            )
    timings = sorted(r["seconds"] for r in outcomes)
    summary = {
        "cases": len(outcomes),
        "sandboxed_queries": checks,
        "pattern": sum(
            o["observed"]["pattern"] == o["expected"]["pattern"] for o in outcomes
        ),
        "exact": sum(o["observed"] == o["expected"] for o in outcomes),
        "false_alarms": sum(
            o["observed"]["pattern"] != "stable"
            for o in outcomes
            if o["expected"]["pattern"] == "stable"
        ),
        "median_seconds": timings[49],
        "p95_seconds": timings[94],
        "limitation": "SQLite fixture suite, rules only. Five predefined scenarios, 20 variations per scenario. Exact requires matching the pattern, plant and first affected day.",
    }
    print(summary)
    Path("examples/benchmark.json").write_text(
        json.dumps({"summary": summary, "runs": outcomes}, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
