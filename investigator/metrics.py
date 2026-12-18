"""Summarize observations and keep causal claims separate from descriptive tests."""

import math
from collections import defaultdict
from datetime import date, timedelta
from statistics import mean


def daily(rows):
    out = defaultdict(lambda: [0, 0, 0.0])
    missing = 0
    for row in rows:
        try:
            day = date.fromisoformat(str(row[0])[:10])
        except ValueError:
            missing += 1
            continue
        entry = out[day]
        entry[0] += 1
        if len(row) == 1 or row[1] is not None:
            val = float(row[1]) if len(row) > 1 else 1.0
            if math.isfinite(val):
                entry[1] += 1
                entry[2] += val
    return dict(out), missing


def delta(old, new):
    return round(100 * (new - old) / abs(old), 3) if old else None


def compare(points, end, days):
    dates = [end - timedelta(days=i) for i in reversed(range(2 * days))]
    vals = [points.get(d, [0, 0, 0.0]) for d in dates]

    def summary(v):
        n, valid, total = map(sum, zip(*v))
        return {
            "rows": n,
            "valid": valid,
            "total": round(total, 4),
            "average": round(total / valid, 4) if valid else None,
            "active_days": sum(x[0] > 0 for x in v),
        }

    before, after = summary(vals[:days]), summary(vals[days:])
    changes = {
        k: delta(before[k], after[k]) if after[k] is not None else None
        for k in ("rows", "total", "average")
    }
    return {
        "start": dates[0].isoformat(),
        "split": dates[days].isoformat(),
        "end": end.isoformat(),
        "before": before,
        "after": after,
        "change_pct": changes,
        "series": [round(r[2], 4) for r in vals],
    }


def classify(primary, peer=None, linked=False):
    b, a = primary["before"], primary["after"]
    row = primary["change_pct"]["rows"]
    value = primary["change_pct"]["average"]
    if b["active_days"] < max(2, len(primary["series"]) // 4) or b["rows"] < 10:
        return "insufficient_history"
    if b["valid"] < b["rows"] * 0.95 or a["valid"] < a["rows"] * 0.95:
        return "missing_values"
    if not a["rows"]:
        return "missing_window"
    if row is not None and row <= -20:
        if linked and peer and peer["change_pct"]["rows"] is not None:
            pc = peer["change_pct"]["rows"]
            if pc > -10 and row - pc <= -20:
                return "coverage_gap"
        return "volume_drop"
    if row is not None and row >= 20:
        return "volume_spike"
    if value is not None and abs(value) >= 20:
        return "value_drop" if value < 0 else "value_spike"
    if abs(primary["change_pct"]["total"] or 0) >= 20:
        return "mixed_change"
    return "stable"


def contrast(main, peer):
    """Use the owner's libraries for descriptive checks on aligned daily totals."""
    import numpy as np

    from .stats import _pearson_arrays, difference_in_differences

    a, b = main["series"], peer["series"]
    n = len(a) // 2
    if not mean(a[:n]) or not mean(b[:n]):
        return {"status": "insufficient baseline"}
    x = [100 * i / mean(a[:n]) for i in a]
    y = [100 * i / mean(b[:n]) for i in b]
    did = difference_in_differences(
        pre_treated=mean(x[:n]),
        pre_control=mean(y[:n]),
        post_treated=mean(x[n:]),
        post_control=mean(y[n:]),
    )
    rho = None
    if max(x) > min(x) and max(y) > min(y):
        rho = _pearson_arrays(np.asarray(x), np.asarray(y))
    return {
        "descriptive_did_points": did,
        "pearson_r": round(rho, 4) if rho is not None and math.isfinite(rho) else None,
        "identification": "none",
        "baseline_index": 100,
        "limitations": "Related series may share drivers. No assigned treatment or validated parallel trends.",
    }
