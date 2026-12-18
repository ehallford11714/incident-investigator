"""Fail closed on dirty measurements before attributing an operational loss."""

import math
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

from .escalation import route

GATEWAY = (
    "gateway.expected_packets",
    "gateway.accepted_packets",
    "gateway.rejected_packets",
)


def reading(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return "null_value"
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, float)):
        return "type_mismatch"
    try:
        if not math.isfinite(float(value)):
            return "nonfinite"
    except (OverflowError, ValueError):
        return "nonfinite"


def event_day(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value).date()
        except ValueError:
            pass


class Quality:
    def __init__(self, end, days):
        self.end = end
        self.days = days
        self.start = end - timedelta(days=2 * days - 1)
        self.issues = Counter()

    def clean(self, metric, rows, spatial=False):
        """Retain row counts. An invalid reading cannot contribute to value totals."""
        result = []
        for row in rows:
            day = event_day(row[0])
            if day is None:
                self.issues["invalid_time", metric] += 1
                continue
            if not self.start <= day <= self.end:
                continue
            if spatial and not re.fullmatch(r"[A-Za-z0-9_-]{1,24}", str(row[-1] or "")):
                self.issues["invalid_key", metric] += 1
                continue
            if len(row) > 1:
                code = reading(row[1])
                if (
                    not code
                    and (metric in GATEWAY or metric == "rollout.parser_build")
                    and (row[1] < 0 or int(row[1]) != row[1])
                ):
                    code = "type_mismatch"
                if code:
                    self.issues[code, metric] += 1
                    row = (row[0], None, *row[2:])
            result.append(row)
        return result

    def packets(self, raw, probes):
        """One gateway interval per plant. Never offset missing rows with duplicates elsewhere."""
        if not all(k in probes for k in GATEWAY):
            return
        if any(
            code in {"invalid_key", "invalid_time"}
            and name in (*GATEWAY, "production.energy_kwh")
            for code, name in self.issues
        ):
            # Without identities, a failed join cannot establish a lost record.
            return
        counters = defaultdict(dict)
        for name in GATEWAY:
            for when, value, site in probes[name]:
                slot = counters[site, str(when)]
                if name in slot:
                    self.issues["key_conflict", name] += 1
                slot[name] = value
        counts = Counter((site, str(when)) for when, _, site in raw)
        days_seen = defaultdict(set)
        for key in counters.keys() | counts.keys():
            site, when = key
            days_seen[site].add(event_day(when))
            slot = counters.get(key, {})
            if len(slot) != 3:
                self.issues["coverage_gap", "gateway"] += 1
                continue
            expected, accepted, rejected = (slot[k] for k in GATEWAY)
            if None in (expected, accepted, rejected):
                continue
            if expected != accepted + rejected:
                self.issues["packet_imbalance", "gateway"] += 1
            gap = int(accepted) - counts[key]
            if gap:
                self.issues[
                    "dropped_rows" if gap > 0 else "extra_rows", "production"
                ] += abs(gap)
        # Detect a whole missing day even if both reporting streams disappear.
        for seen in days_seen.values():
            if all(self.start + timedelta(days=i) in seen for i in range(self.days)):
                missing = sum(
                    self.end - timedelta(days=i) not in seen for i in range(self.days)
                )
                if missing:
                    self.issues["missing_window", "production and gateway"] += missing

    def routes(self):
        items = [
            route(code, f"{metric} · {count:,} affected {unit(code)}.")
            for (code, metric), count in sorted(self.issues.items())
        ]
        return sorted(items, key=lambda item: item["priority"])


def unit(code):
    return {
        "missing_window": "plant-days",
        "packet_imbalance": "intervals",
        "coverage_gap": "intervals",
    }.get(code, "records")
