import json
import sqlite3

import pytest

from investigator.agent import investigate, write
from investigator.demo import END, create
from investigator.escalation import FINDINGS, ROUTES
from investigator.etl import (
    defect,
    example,
    numeric_cast,
    read_rows,
    reconcile,
    routes,
    write_result,
)
from investigator.source import connect


def test_full_repair_and_idempotence(tmp_path):
    contract, rows, source = example()
    before = json.dumps([rows, source])
    report, staged = reconcile(contract, rows, source)
    assert json.dumps([rows, source]) == before
    assert report["planned_repairs"] == {
        "restore_field": 3,
        "cast": 1,
        "deduplicate": 1,
        "replay": 2,
    }
    assert report["verified_rows"] == len(source) == 8
    assert source == staged
    assert {r["code"] for r in routes(report)} == {
        "dropped_rows",
        "null_value",
        "type_mismatch",
        "schema_drift",
        "duplicate",
    }
    assert all(r["owner"] and r["verify"] and r["action"] for r in routes(report))
    twice, again = reconcile(contract, staged, source)
    assert again == staged and not twice["planned_repairs"]
    assert not twice["findings"] and routes(twice)[0]["status"] == "monitor"
    write_result(tmp_path / "dry", report, staged)
    assert not (tmp_path / "dry/staged.jsonl").exists()
    dest = tmp_path / "apply"
    write_result(dest, report, staged, True)
    assert read_rows(dest / "staged.jsonl") == source
    with pytest.raises(FileExistsError):
        write_result(dest, report, staged, True)


def test_completely_missing_partition_and_equal_counts():
    contract, _, source = example()
    report, staged = reconcile(contract, [], source)
    assert staged == source and report["planned_repairs"]["replay"] == len(source)
    # A duplicate cannot conceal a lost key.
    dirty = source[1:] + [source[-1]]
    report, staged = reconcile(contract, dirty, source)
    assert staged == source and report["planned_repairs"] == {
        "deduplicate": 1,
        "replay": 1,
    }


@pytest.mark.parametrize(
    "fault",
    [
        "invalid_key",
        "extra_rows",
        "key_conflict",
        "value_mismatch",
        "schema_drift",
        "bad_record",
    ],
)
def test_ambiguous_data_is_held(tmp_path, fault):
    contract, _, source = example()
    rows = [r.copy() for r in source]
    if fault == "invalid_key":
        rows[0]["at"] = "not a time"
    elif fault == "extra_rows":
        rows[0]["meter"] = "private-value-123"
    elif fault == "key_conflict":
        rows.append(dict(rows[-1], samples=55))
    elif fault == "value_mismatch":
        rows[-1]["kwh"] = 0
    elif fault == "schema_drift":
        rows[-1]["private-value-123"] = 12
    else:
        rows.append(None)
    report, staged = reconcile(contract, rows, source)
    assert report["status"] == "hold" and staged is None
    assert report["quarantine_lines"] and fault in [r["code"] for r in routes(report)]
    write_result(tmp_path / "held", report, staged, True)
    assert not (tmp_path / "held/staged.jsonl").exists()
    for file in (tmp_path / "held").iterdir():
        assert "private-value-123" not in file.read_text(encoding="utf8")


def test_untrusted_source():
    contract, _, source = example()
    for ref in (None, [], source + source, [{}], [dict(source[0], samples="12")]):
        report, staged = reconcile(contract, source, ref)
        assert staged is None and report["status"] == "hold"
        assert routes(report)[0]["code"] == (
            "unverified" if ref is None else "invalid_reference"
        )
    with pytest.raises(ValueError):
        reconcile(dict(contract, nullable=["meter"]), source, source)


def test_type_contract():
    assert defect(True, "integer") == "type_mismatch"
    assert defect(None, "integer", True) is None
    assert defect("   ", "string", True) == "null_value"
    assert defect(float("inf"), "number") == "nonfinite"
    assert defect("2026-01-10", "timestamp") == "invalid_time"
    assert numeric_cast("100.0000000000000001", "number", 100) is None
    assert numeric_cast("012", "integer", 12) is None
    assert numeric_cast("0", "integer", 0) == 0
    assert numeric_cast("12.5", "integer", 12) is None
    assert numeric_cast("1.2e1", "integer", 12) == 12


def test_invalid_lines_are_visible(tmp_path):
    path = tmp_path / "batch.jsonl"
    path.write_bytes(b'{"x":1,"x":2}\n\xff\n\n{"x":1}\n')
    assert read_rows(path) == [None, None, None, {"x": 1}]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            "DELETE FROM production WHERE observed_at='2026-06-26 10:00:00' AND plant_code='RIDGE' AND array_no=1",
            "dropped_rows",
        ),
        ("DELETE FROM production WHERE observed_at LIKE '2026-06-26%'", "dropped_rows"),
        (
            "DELETE FROM production WHERE observed_at LIKE '2026-06-26%'; DELETE FROM gateway WHERE received_at LIKE '2026-06-26%'",
            "missing_window",
        ),
        (
            "UPDATE gateway SET expected_packets=17 WHERE plant_code='OPAL'",
            "packet_imbalance",
        ),
        ("UPDATE production SET energy_kwh='bad' WHERE array_no=11", "type_mismatch"),
        ("UPDATE weather SET irradiance_wm2='bad'", "type_mismatch"),
        (
            "UPDATE production SET observed_at='2026-06-24 garbage' WHERE observed_at='2026-06-24 13:00:00'",
            "invalid_time",
        ),
    ],
)
def test_live_quality_gates(tmp_path, change, expected):
    path = tmp_path / "fleet.db"
    create(path, "stable")
    with sqlite3.connect(path) as c:
        c.executescript(change)
    before = path.read_bytes()
    with connect(str(path)) as db:
        r = investigate(db, "energy", metric="production.energy_kwh", end=END)
    assert path.read_bytes() == before
    assert r["quality_hold"] and not r["detail"] and not r["contrast"]
    assert r["finding"] == expected
    dest = tmp_path / "out"
    write(r, dest)
    assert (
        r["escalations"]
        == json.loads((dest / "escalation.json").read_text(encoding="utf8"))["routes"]
    )
    assert "Data quality hold" in (dest / "report.html").read_text(encoding="utf8")


def test_sparse_nulls_dont_pass_as_stable(tmp_path):
    p = tmp_path / "meter.db"
    with sqlite3.connect(p) as c:
        c.execute("CREATE TABLE meter(observed_at TIMESTAMP, kwh REAL)")
        c.executemany(
            "INSERT INTO meter VALUES (?,?)",
            [(f"2026-06-{day}", 3) for day in range(15, 29) for _ in range(10)]
            + [("2026-06-25", None)],
        )
    with connect(str(p)) as db:
        r = investigate(db, "energy", metric="meter.kwh", end=END)
    assert r["finding"] == "null_value" and r["primary"]["after"]["valid"] == 70
    assert r["primary"]["after"]["average"] == 3


def test_all_codes_have_an_owner():
    assert ROUTES.keys() == FINDINGS.keys()
