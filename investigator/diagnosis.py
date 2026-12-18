"""Localize a change, then reconcile independent observations. No fixture imports."""

import re
from collections import defaultdict
from datetime import date, timedelta

from .metrics import compare, daily

PROBES = (
    "weather.irradiance_wm2",
    "gateway.rejected_packets",
    "gateway.expected_packets",
    "gateway.accepted_packets",
    "dispatch.export_limit_pct",
    "rollout.parser_build",
)


def drill(db, key, rows, end, days, probes=None):
    """Choose the largest site loss and test explanations at that location."""
    start = end - timedelta(days=days - 1)
    sites = defaultdict(list)
    for when, value, site in rows:
        if isinstance(site, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,24}", site):
            sites[site].append((when, value))
    panels = {}
    for site, records in sorted(sites.items()):
        values, _ = daily(records)
        panel = compare(values, end, days)
        if panel["before"]["active_days"] == days and panel["before"]["total"] > 0:
            panels[site] = panel
    if not panels:
        return None
    site = min(panels, key=lambda k: panels[k]["change_pct"]["total"])
    p = panels[site]
    if p["change_pct"]["total"] > -20:
        return {"pattern": "stable", "site": None, "panels": panels, "checks": {}}
    baseline = p["before"]["total"] / days
    onset = next(
        (
            start + timedelta(days=i)
            for i, v in enumerate(p["series"][days:])
            if v < baseline * 0.7
        ),
        None,
    )
    checks = {}
    releases = []
    for k in PROBES:
        if k not in db.metrics or "plant_code" not in db.catalog[db.metrics[k].table]:
            continue
        data = probes[k] if probes is not None else db.read(k, "plant_code")
        if k.startswith("rollout."):
            for ts, build, plant in data:
                if build is None or not re.fullmatch(
                    r"[A-Za-z0-9_-]{1,24}", str(plant)
                ):
                    continue
                when = date.fromisoformat(str(ts)[:10])
                if start - timedelta(days=days) <= when <= end:
                    releases.append(
                        {"day": when.isoformat(), "plant": plant, "build": int(build)}
                    )
            continue
        vals, _ = daily([(t, v) for t, v, s in data if s == site])
        checks[k] = compare(vals, end, days)

    def measure(name, field="total"):
        result = checks.get(name)
        if (
            not result
            or min(result[x]["active_days"] for x in ("before", "after")) < days
        ):
            return None
        if any(result[z]["rows"] != result[z]["valid"] for z in ("before", "after")):
            return None
        return result["after"][field]

    def change(name):
        if measure(name) is not None:
            return checks[name]["change_pct"]["average"]

    expected = measure("gateway.expected_packets")
    accepted = measure("gateway.accepted_packets")
    rejects = measure("gateway.rejected_packets")
    light = change("weather.irradiance_wm2")
    cap = change("dispatch.export_limit_pct")
    pattern = "unexplained"
    if None not in (expected, accepted, rejects, light, cap) and expected > 0:
        complete = expected == accepted + rejects and accepted == p["after"]["rows"]
        if complete and rejects / expected > 0.2 and abs(light) < 10 and abs(cap) < 10:
            pattern = "packet_rejection"
        elif complete and rejects == 0 and light <= -20 and abs(cap) < 10:
            pattern = "low_sunlight"
        elif complete and rejects == 0 and cap <= -20 and abs(light) < 10:
            pattern = "export_limit"
    return {
        "pattern": pattern,
        "site": site,
        "onset": onset.isoformat() if onset else None,
        "panels": panels,
        "checks": checks,
        "releases": sorted(releases, key=lambda x: x["day"]),
        "expected": expected,
        "accepted": accepted,
        "rejected": rejects,
        "sunlight_pct": light,
        "limit_pct": cap,
    }


def detail_lines(detail, queries):
    if not detail:
        return []
    lines = [
        "",
        "## Plant comparison",
        "",
        "| Plant | Previous kWh | Current kWh | Change |",
        "|---|---:|---:|---:|",
    ]
    for plant, p in detail["panels"].items():
        lines.append(
            f"| {plant} | {p['before']['total']:,.1f} | {p['after']['total']:,.1f} | {p['change_pct']['total']:+.1f}% |"
        )
    if not detail["site"]:
        return lines
    site = detail["site"]
    lines += ["", f"The largest proportional loss was at **{site}** (E1)."]
    if detail["onset"]:
        lines += [
            "",
            f"The first comparison day below 70% of the prior daily mean was **{detail['onset']}**.",
        ]
    refs = {q["metric"]: "E" + str(i) for i, q in enumerate(queries, 1)}
    for key, label in [
        ("sunlight_pct", "Average irradiance"),
        ("limit_pct", "Average export limit"),
    ]:
        metric = (
            "weather.irradiance_wm2"
            if key == "sunlight_pct"
            else "dispatch.export_limit_pct"
        )
        if detail[key] is not None:
            lines += ["", f"{label} changed by {detail[key]:+.1f}% ({refs[metric]})."]
    for k in ("expected", "accepted", "rejected"):
        if detail[k] is not None:
            lines += [
                "",
                f"Packets {k} during the comparison period · {detail[k]:,.0f} ({refs['gateway.' + k + '_packets']}).",
            ]
    if detail["pattern"] == "packet_rejection":
        lines += [
            "",
            "Accepted packets match the number of recorded production samples. Rejected packets account for the entire gap against expected volume. Actual generation during those gaps is unknown.",
        ]
    for rel in detail.get("releases", []):
        plant = rel["plant"]
        effect = detail["panels"].get(plant, {}).get("change_pct", {}).get("total")
        suffix = (
            f" Recorded energy changed by {effect:+.1f}%." if effect is not None else ""
        )
        lines += [
            "",
            f"Build {rel['build']} reached {plant} on {rel['day']} ({refs['rollout.parser_build']}).{suffix}",
        ]
    if detail.get("releases"):
        lines += [
            "",
            "Timing alone cannot establish that a deployment caused the incident.",
        ]
    return lines
