import json
import sqlite3
from datetime import date

import pytest

from investigator.agent import choose_id, investigate, write
from investigator.demo import CASES, END, create
from investigator.plans import checked_sql
from investigator.source import connect


@pytest.mark.parametrize("case", CASES)
def test_blind_localization(tmp_path, case):
    p = tmp_path / "day.sqlite"
    key = create(p, case, 93)
    before = p.read_bytes()
    with connect(str(p)) as db:
        report = investigate(db, "Investigate total production energy in kWh", end=END)
        assert report["finding"] == key["pattern"]
        assert report["detail"]["site"] == key["plant"]
        assert report["detail"].get("onset") == key["onset"]
        assert report["identification"] == "none"
        assert all(q["sandbox"] == "passed" for q in report["queries"])
        with pytest.raises(sqlite3.OperationalError):
            db.conn.execute("DELETE FROM production")
        readme = write(report, tmp_path / "incident")
        assert "Evidence trail" in readme.read_text(encoding="utf8")
        assert (
            json.loads((readme.parent / "evidence.json").read_text())["metric"]
            == "production.energy_kwh"
        )
    assert p.read_bytes() == before


def test_catalog_and_privacy(tmp_path):
    p = tmp_path / "custom.sqlite"
    with sqlite3.connect(p) as c:
        c.executescript("""
        CREATE TABLE batches(batch_no INTEGER PRIMARY KEY,processed_at DATE,secret_token TEXT);
        CREATE TABLE exports(batch_no INTEGER REFERENCES batches(batch_no),size_mb REAL);
        INSERT INTO batches VALUES (1,'2026-01-02','hidden-secret');
        INSERT INTO exports VALUES (1,9.8);
        """)
    with connect(str(p)) as db:
        assert "secret_token" not in db.catalog["batches"]
        assert db.read("exports.size_mb") == [("2026-01-02", 9.8)]
        assert "JOIN" in db.trace[0]["sql"]
        result = investigate(
            db, "exports", metric="exports.size_mb", end=date(2026, 1, 9)
        )
        assert result["finding"] == "insufficient_history"
        assert "hidden-secret" not in json.dumps(result)
        with pytest.raises(ValueError):
            investigate(db, "anything", metric="invalid")
        with pytest.raises(ValueError):
            db.read("exports.size_mb", "secret_token")
    with pytest.raises(ValueError), connect(str(p), "public;DROP"):
        pass


def test_reject_bad_plan():
    assert choose_id("select * from foo", ["valid.rows"], []) == "valid.rows"
    with pytest.raises(ValueError):
        checked_sql({}, {"kind": "mutate"}, 20)


def test_alternative_explanation(tmp_path):
    f = tmp_path / "fixture.db"
    create(f)
    with connect(str(f)) as db:
        r = investigate(db, "power", metric="production.energy_kwh", end=END)
    d = r["detail"]
    assert d["expected"] - d["accepted"] == d["rejected"] == 480
    assert d["accepted"] == d["panels"][d["site"]]["after"]["rows"]
    assert len({x["plant"] for x in d["releases"]}) == 2
    assert len({x["build"] for x in d["releases"]}) == 1
    assert abs(d["sunlight_pct"]) < 10


def test_missing_evidence(tmp_path):
    f = tmp_path / "fixture.db"
    create(f)
    with sqlite3.connect(f) as c:
        c.execute("DELETE FROM weather")
    with connect(str(f)) as db:
        r = investigate(db, "power", metric="production.energy_kwh", end=END)
    assert r["finding"] == "unexplained"


def test_llm_cannot_submit_queries(tmp_path, monkeypatch):
    import sys
    import types

    class Stub:
        def __init__(self, model):
            self.backend = types.SimpleNamespace(stats=[])

        def __call__(self, stage, **kwargs):
            return types.SimpleNamespace(
                metric="DELETE FROM gateway",
                peer="drop table",
                query="power",
                runbook="other",
                question="<script>alert('x')</script>",
            )

    monkeypatch.setitem(
        sys.modules, "investigator.llm", types.SimpleNamespace(Planner=Stub)
    )
    p = tmp_path / "a.db"
    create(p)
    with connect(str(p)) as db:
        r = investigate(db, "production energy kWh", model="local", end=END)
    assert r["metric"] == "production.energy_kwh"
    assert not r["review_question"] and len(r["notes"]) == 4
    assert all(q["sql"].startswith("SELECT ") for q in r["queries"])
