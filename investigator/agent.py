"""Bounded investigation. The model selects IDs. Code owns every query and finding."""

import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from .diagnosis import detail_lines, drill
from .metrics import classify, compare, contrast, daily
from .retrieval import retrieve, runbooks

FINDINGS = {
    "packet_rejection": (
        "Gateway rejections explain missing measurements",
        "Reconcile the rejected payloads with the meter buffer and replay a sample offline before recovering the gap.",
    ),
    "low_sunlight": (
        "Lower solar irradiance at the affected plant",
        "Check an independent weather station and compare energy per unit of sunlight.",
    ),
    "export_limit": (
        "Lower grid export limit at the affected plant",
        "Confirm the dispatch order and its effective time with operations.",
    ),
    "unexplained": (
        "Localized loss with insufficient supporting evidence",
        "Request inverter fault logs and cross-check the revenue meter. Keep the incident open.",
    ),
    "coverage_gap": (
        "Fewer child events per parent record",
        "Compare collector counts with upstream activity. Missing events and a real behavior change can both produce this pattern.",
    ),
    "missing_values": (
        "Incomplete measurement",
        "Check null rates, schema changes and units before estimating impact.",
    ),
    "missing_window": (
        "No observations in the comparison window",
        "Verify the ingestion watermark and reporting calendar.",
    ),
    "insufficient_history": (
        "Insufficient reference data",
        "Check the selected date and collect more baseline history.",
    ),
    "value_drop": (
        "Lower average per recorded event",
        "Check measurement units and the mix of events.",
    ),
    "value_spike": (
        "Higher average per recorded event",
        "Check measurement units and unusual large events.",
    ),
    "volume_drop": (
        "Fewer recorded events",
        "Compare source counts with ingestion logs for the same dates.",
    ),
    "volume_spike": (
        "More recorded events",
        "Check retries, duplicates and upstream volume.",
    ),
    "mixed_change": (
        "Combined change in total",
        "Decompose the total by event count and value.",
    ),
    "stable": (
        "No threshold crossed",
        "Check the date range, metric definition and affected cohort.",
    ),
}


def choose_id(proposal, allowed, trace):
    proposal = proposal.strip().strip("`").split(" | ", 1)[0]
    if proposal in allowed:
        return proposal
    trace.append("Invalid selection rejected. Used first ranked option.")
    return allowed[0]


def investigate(
    db,
    incident,
    *,
    model=None,
    metric=None,
    peer=None,
    days=7,
    end=None,
    embed=False,
    folder=None,
):
    if not 3 <= days <= 90:
        raise ValueError("Window length must be 3 to 90 days.")
    if not db.metrics:
        raise ValueError(
            "No usable event timestamps or dated parent relationships in schema."
        )
    if metric and metric not in db.metrics or peer and peer not in db.metrics:
        raise ValueError("Unknown metric. Use the catalog command for available IDs.")
    start = len(db.trace)
    trace = []
    brain = None
    if model:
        from .llm import Planner

        brain = Planner(model)
    question = " ".join(incident.split())[:1500]
    candidates = retrieve(
        question, {k: m.description for k, m in db.metrics.items()}, 8, embed
    )
    if not metric:
        chosen = candidates[0]
        if brain:
            chosen = brain(
                "choose",
                incident=question,
                candidates={
                    k: db.metrics[k].description.partition(" | ")[2] for k in candidates
                },
            ).metric
        metric = choose_id(chosen, candidates, trace)
    primary = db.metrics[metric]
    spatial = (
        metric == "production.energy_kwh" and "plant_code" in db.catalog[primary.table]
    )
    raw = db.read(metric, "plant_code" if spatial else None)
    points, invalid = daily(raw)
    end = end or datetime.now(UTC).date() - timedelta(days=1)
    main = compare(points, end, days)
    main["invalid_dates"] = invalid
    # Parents of the event table are the natural volume references.
    nearby = [primary.via[1]] if primary.via else []
    nearby += sorted({c for a, b, c, d in db.links if a == primary.table})
    nearby += sorted({a for a, b, c, d in db.links if c == primary.table})
    options = list(
        dict.fromkeys(
            [n + ".rows" for n in nearby if n + ".rows" in db.metrics]
            + [
                k
                for k in candidates
                if k.endswith(".rows") and db.metrics[k].table != primary.table
            ]
        )
    )
    if spatial:
        # Always offer explanatory observations even if lexical ranking surfaced only measures.
        checks = [
            "weather.irradiance_wm2",
            "gateway.expected_packets",
            "gateway.accepted_packets",
            "dispatch.export_limit_pct",
        ]
        options = [k for k in checks if k in db.metrics] + options
    if not options:
        options = [k for k in candidates if db.metrics[k].table != primary.table]
    options = [k for k in options if k != metric][:6]
    prompt = metric + " " + question
    if peer == metric:
        raise ValueError("Reference must differ from the primary metric.")
    if not peer and options:
        proposed = options[0]
        if brain:
            step = brain(
                "follow",
                metric=primary.description,
                changes=main["change_pct"],
                choices=options,
            )
            proposed = step.peer
            prompt += " " + step.query[:150]
        peer = choose_id(proposed, options, trace)
    other = stats = None
    linked = bool(primary.via and peer == primary.via[1] + ".rows")
    if peer:
        peer_rows, peer_bad = daily(db.read(peer))
        other = compare(peer_rows, end, days)
        other["invalid_dates"] = peer_bad
        if (
            min(
                main["before"]["active_days"],
                other["before"]["active_days"],
                main["after"]["active_days"],
                other["after"]["active_days"],
            )
            >= 2
        ):
            stats = contrast(main, other)
    finding = classify(main, other, linked)
    detail = drill(db, metric, raw, end, days) if spatial else None
    if detail and finding not in ("insufficient_history", "missing_values"):
        finding = detail["pattern"]
    if invalid:
        finding = "missing_values"
    books = runbooks(folder)
    if not books:
        raise ValueError("Runbook directory has no readable Markdown guides.")
    refs = retrieve(prompt + " " + FINDINGS[finding][0], books, 3, embed)
    selected = refs[0]
    follow_up = None
    if brain:
        review = brain(
            "review",
            facts={
                "metric": metric,
                "change": main["change_pct"],
                "peer": peer,
                "peer_change": other["change_pct"] if other else {},
                "pattern": finding,
                "site": detail.get("site") if detail else None,
            },
            references={k: books[k] for k in refs},
        )
        selected = choose_id(review.runbook, refs, trace)
        q = " ".join(review.question.split())
        if re.fullmatch(r"[A-Za-z ,.'()_-]{8,230}\?", q):
            follow_up = q
        else:
            trace.append("Excluded unverified model wording.")
    return {
        "detail": detail,
        "version": 1,
        "metric": metric,
        "peer": peer,
        "finding": finding,
        "identification": "none",
        "window_days": days,
        "primary": main,
        "reference": other,
        "contrast": stats,
        "runbook": selected,
        "next_check": FINDINGS[finding][1],
        "review_question": follow_up,
        "queries": db.trace[start:],
        "planner": model or "rules",
        "model_calls": brain.backend.stats if brain else [],
        "retrieval": {
            "method": "TF-IDF + nomic-embed-text" if embed else "TF-IDF",
            "candidates": candidates,
            "references": options,
            "runbooks": refs,
        },
        "notes": trace,
    }


def markdown(r):
    p = r["primary"]
    prior = date.fromisoformat(p["split"]) - timedelta(days=1)
    lines = [
        f"# Incident review · {r['metric']}",
        "",
        "Synthetic scenario"
        if r.get("source") == "synthetic"
        else "Local investigation",
        "",
        f"**{FINDINGS[r['finding']][0]}**",
        "",
        f"Baseline {p['start']} through {prior}. Comparison {p['split']} through {p['end']}.",
        "",
        "## Observed changes",
        "",
        "| Evidence | Measure | Baseline | Comparison | Change |",
        "|---|---|---:|---:|---:|",
    ]

    def fmt(v):
        return "n/a" if v is None else f"{v:,.2f}".removesuffix(".00")

    for i, (key, item) in enumerate(((r["metric"], p), (r["peer"], r["reference"])), 1):
        if not item:
            continue
        measures = ["rows"] if key.endswith(".rows") else ["rows", "total", "average"]
        for field in measures:
            x = item["change_pct"][field]
            change = "n/a" if x is None else f"{x:+.1f}%"
            lines.append(
                f"| E{i} · {key} | {field} | {fmt(item['before'][field])} | {fmt(item['after'][field])} | {change} |"
            )
    lines += detail_lines(r["detail"], r["queries"])
    lines.extend(["", "## Interpretation", "", r["next_check"]])
    if r["contrast"] and "descriptive_did_points" in r["contrast"]:
        c = r["contrast"]
        lines += [
            "",
            (
                f"With both baseline daily totals indexed to 100, the difference in changes was "
                f"{c['descriptive_did_points']:+.2f} points. Daily Pearson correlation was {fmt(c['pearson_r'])} (E1 and E2)."
            ),
        ]
    lines += [
        "",
        "This is descriptive evidence. A causal effect has not been established.",
        (
            "The alert rules use a 20% change threshold. Missing dates count as zero activity. "
            "A parent timestamp approximates event time when a child has no date."
        ),
        "",
        f"Selected runbook · {r['runbook']}",
    ]
    if r["review_question"]:
        lines += ["", "### Suggested question for review", "", r["review_question"]]
    lines += ["", "## Evidence trail", ""]
    for i, q in enumerate(r["queries"], 1):
        item = (
            (r["primary"] if i == 1 else r["reference"])
            if i <= 2 and q["metric"] in (r["metric"], r["peer"])
            else None
        )
        quality = f"{item['invalid_dates']} unusable dates · " if item else ""
        lines += [
            f"**E{i}** · {q['metric']} · {q['rows']} rows read · {quality}sandbox passed",
            "",
            "~~~sql",
            q["sql"],
            "~~~",
            "",
        ]
    lines += [f"Planner · {r['planner']}  |  Retrieval · {r['retrieval']['method']}"]
    lines += ["", *r["notes"]]
    return "\n".join(lines).strip() + "\n"


def write(report, path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=False)
    (path / "report.md").write_text(markdown(report), encoding="utf8")
    (path / "evidence.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )
    from .dashboard import page

    (path / "report.html").write_text(
        page(report, FINDINGS[report["finding"]][0]), encoding="utf8"
    )
    return path / "report.md"
