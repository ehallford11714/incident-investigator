"""A fully synthetic utility. Only the generator knows which fault was injected."""

import random
import sqlite3
from datetime import date, timedelta
from math import pi, sin
from pathlib import Path

DDL = (Path(__file__).resolve().parents[1] / "schema.sql").read_text(encoding="utf-8")
END = date(2026, 6, 28)
CASES = ("packet_rejection", "low_sunlight", "export_limit", "unexplained", "stable")
PLANTS = ("CEDAR", "LYNX", "OPAL", "RIDGE")


def generate(kind="packet_rejection", seed=17):
    if kind not in CASES:
        raise ValueError("Unknown scenario")
    rng = random.Random(seed)
    target = rng.choice(PLANTS)
    start = END - timedelta(days=rng.randint(4, 6))
    retained = rng.randint(2, 5)
    rows = {k: [] for k in ("production", "weather", "gateway", "dispatch", "rollout")}
    for plant in PLANTS:
        changed = plant in (target, PLANTS[(PLANTS.index(target) + 1) % 4])
        rollout = start if plant == target else start - timedelta(days=4)
        for i in range(28):
            day = END - timedelta(days=27 - i)
            active = day >= start and plant == target
            build = 204 if changed and day >= rollout else 203
            if i == 0 or (changed and day == rollout):
                rows["rollout"].append((f"{day} 05:30:00", plant, build))
            # Some unrelated sites also received an update. A release alone proves nothing.
            for hour in range(7, 17):
                when = f"{day} {hour:02d}:00:00"
                scale = retained / 12 if active else 1
                sunlight = round(
                    950
                    * sin(pi * (hour - 6) / 11)
                    * rng.uniform(0.93, 1.07)
                    * (scale if kind == "low_sunlight" else 1),
                    2,
                )
                rows["weather"].append(
                    (when, plant, sunlight, round(rng.uniform(18, 36), 2))
                )
                limit = round(100 * scale, 2) if kind == "export_limit" else 100
                rows["dispatch"].append((when, plant, limit))
                accepted = retained if active and kind == "packet_rejection" else 12
                rows["gateway"].append(
                    (when, plant, 12, accepted, 12 - accepted, build)
                )
                for panel in range(12):
                    kwh = sunlight / 10 * rng.uniform(0.98, 1.02) * limit / 100
                    if active and kind == "unexplained":
                        kwh *= scale
                    if panel < accepted:
                        rows["production"].append(
                            (when, plant, panel + 1, round(kwh, 4))
                        )
    return rows, {
        "pattern": kind,
        "plant": target if kind != "stable" else None,
        "onset": start.isoformat() if kind != "stable" else None,
    }


def seed_empty(conn, kind="packet_rejection", seed=17, pg=False):
    """For test fixtures only. DDL has no destructive statements."""
    rows, answer = generate(kind, seed)
    cur = conn.cursor()
    for sql in DDL.split(";"):
        if sql.strip():
            cur.execute(sql)
    for table, values in rows.items():
        marks = ",".join(["%s" if pg else "?"] * len(values[0]))
        cur.executemany(f"INSERT INTO {table} VALUES ({marks})", values)
    cur.close()
    return answer


def create(path, kind="packet_rejection", seed=17):
    path = Path(path)
    path.touch(exist_ok=False)
    conn = sqlite3.connect(path)
    try:
        key = seed_empty(conn, kind, seed)
        conn.commit()
        return key
    finally:
        conn.close()
