"""Portable, self-contained investigation view. No scripts, analytics or external assets."""

from html import escape as h


def plot(values):
    base = max(max(values), 0)
    low = min(min(values), 0)
    height = max(base - low, 1)
    zero = 145 - 126 * (0 - low) / height
    n = len(values) // 2
    step = 680 / len(values)
    parts = [
        '<svg role="img" aria-label="Daily totals for the previous window and the comparison window" viewBox="0 0 700 166">'
    ]
    for i, value in enumerate(values):
        y = 145 - 126 * (value - low) / height
        color = "#9fb5c9" if i < n else "#067a71"
        parts.append(
            f'<rect x="{10 + (i + 0.09) * step}" y="{min(y, zero)}" width="{step * 0.82}" height="{max(abs(zero - y), 0.5)}" rx="1" fill="{color}"><title>Day {i + 1} · {value:,.2f}</title></rect>'
        )
    parts.append(
        '<path d="M350 4 V158" stroke="#34495e" stroke-dasharray="4 4"/></svg>'
    )
    return "".join(parts)


def page(r, headline):
    p = r["primary"]
    d = r.get("detail")
    tag = "Synthetic scenario" if r.get("source") == "synthetic" else "Local analysis"
    change = p["change_pct"]["total"]
    pct = "n/a" if change is None else f"{change:+.1f}%"
    stats = "".join(
        f"<div>{k}<b>{v}</b></div>"
        for k, v in [
            ("Previous total", f"{p['before']['total']:,.1f}"),
            ("Comparison total", f"{p['after']['total']:,.1f}"),
            ("Change", pct),
        ]
    )
    details = ""
    if d:
        details += "<h2>Which plant changed?</h2><table><tr><th>Plant</th><th>Before · kWh</th><th>After · kWh</th><th>Change</th></tr>"
        for k, panel in d["panels"].items():
            mark = " class=hot" if k == d["site"] else ""
            details += f"<tr{mark}><td>{h(k)}</td><td>{panel['before']['total']:,.1f}</td><td>{panel['after']['total']:,.1f}</td><td>{panel['change_pct']['total']:+.1f}%</td></tr>"
        details += "</table>"
        if d["site"]:
            from .diagnosis import detail_lines

            lines = detail_lines(d, r["queries"])
            details += "".join(
                "<p>" + h(s.replace("**", "")) + "</p>"
                for s in lines
                if s and not s.startswith(("|", "#"))
            )
    trail = ""
    for i, q in enumerate(r["queries"], 1):
        trail += f"<details><summary>E{i} &nbsp; {h(q['metric'])} · {q['rows']:,} rows</summary><pre>{h(q['sql'])}</pre></details>"
    question = h(r.get("review_question") or "")
    warning = (
        "<aside>Data quality hold. Totals cover valid readings only.</aside>"
        if r.get("quality_hold")
        else ""
    )
    routes = "".join(
        f"<p><strong>{h(item['priority'])} · {h(item['owner'])}</strong> · {h(item['title'])}</p><p>{h(item['evidence'])} {h(item['verify'])}</p>"
        for item in r.get("escalations", [])
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Incident review · {h(r["metric"])}</title><style>
*{{box-sizing:border-box}}body{{background:#f3f6f8;color:#152e44;font:16px/1.55 system-ui;margin:0}}
main{{margin:32px auto;max-width:890px;background:white;border-top:6px solid #067a71;padding:clamp(18px,5vw,58px)}}
header,section{{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}}
header,small{{color:#415a70;font-size:.85rem}}header{{font-weight:650}}h1{{font-size:clamp(25px,5vw,39px);line-height:1.13}}
h2{{font-size:1.2rem;margin-top:2em}}b{{display:block;font-size:clamp(20px,4vw,29px);color:#075d57}}
section{{padding:20px 0;border-block:1px solid #dae4ed;font-size:.88rem}}svg{{width:100%;display:block}}
table{{width:100%;border-collapse:collapse;font-size:clamp(12px,2vw,15px)}}td,th{{text-align:right;border-bottom:1px solid #dae4ed;padding:10px 5px}}
td:first-child,th:first-child{{text-align:left}}.hot{{background:#fff2d8;color:#79410a;font-weight:650}}
details{{border-top:1px solid #dae4ed;padding:12px 0}}summary{{cursor:pointer}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}
aside{{background:#edf7f5;padding:1px 20px;margin:24px 0}}@media print{{main{{margin:0;padding:0}}body{{background:white}}}}
</style></head><body><main><header><span>INCIDENT INVESTIGATOR</span><span>{tag} · {p["end"]}</span></header>
<h1>{h(headline)}</h1><p>{h(r["metric"])} · {r["window_days"]}-day windows</p>
{warning}<section>{stats}</section>{plot(p["series"])}
<header><span>Previous · from {p["start"]}</span><span>Comparison · from {p["split"]}</span></header>
{details}<aside><p><strong>Next check</strong> &nbsp;{h(r["next_check"])}</p><p>{question}</p></aside>
<h2>Escalation review</h2>{routes}
<small>Local draft. Unobserved dates count as zero activity. Verify causes independently.</small>
<h2>Inspect the evidence</h2>{trail}<p><small>{h(r["planner"])} · {h(r["retrieval"]["method"])}</small></p></main></body></html>"""
