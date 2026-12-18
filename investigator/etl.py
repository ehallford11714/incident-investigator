"""Validate JSONL loads against a typed contract and a trusted source snapshot.

There is no database writer. A candidate batch is released to a fresh staging
directory only if a second pass proves full, unique, typed key/value equality.
"""

import json
import math
import re
from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .escalation import route, write_escalation

LIMIT = 100_000
KINDS = {"integer", "number", "string", "boolean", "timestamp"}


def validate_contract(contract):
    fields = contract.get("fields", {})
    keys = contract.get("key", [])
    nullable = contract.get("nullable", [])
    if not (
        isinstance(fields, dict)
        and isinstance(keys, list)
        and keys
        and isinstance(nullable, list)
        and all(
            isinstance(f, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", f)
            for f in fields
        )
        and set(fields.values()) <= KINDS
        and set(keys).union(nullable) <= fields.keys()
        and len(set(keys)) == len(keys)
        and not set(keys).intersection(nullable)
        and all(fields[k] in {"integer", "string", "timestamp"} for k in keys)
        and set(contract) <= {"key", "fields", "nullable"}
    ):
        raise ValueError(
            "Invalid contract. Supply typed fields and a unique non-null key."
        )
    return fields, keys, set(nullable)


def defect(value, kind, nullable=False):
    """Strict JSON types. A boolean is never a counter and blanks are not nulls."""
    if value is None:
        return None if nullable else "null_value"
    if isinstance(value, str) and not value.strip():
        return "null_value"
    if isinstance(value, float) and not math.isfinite(value):
        return "nonfinite"
    if kind == "timestamp":
        try:
            if (
                isinstance(value, str)
                and "T" in value
                and datetime.fromisoformat(value).tzinfo
            ):
                return None
        except ValueError:
            pass
        return "invalid_time"
    types = {
        "string": (str,),
        "integer": (int,),
        "number": (int, float),
        "boolean": (bool,),
    }
    return None if type(value) in types[kind] else "type_mismatch"


def inspect_record(row, fields, nullable):
    if not isinstance(row, dict):
        return {None: "bad_record"}
    faults = {}
    if row.keys() - fields.keys():
        faults[None] = "schema_drift"
    for field, kind in fields.items():
        if field not in row:
            faults[field] = "schema_drift"
        elif code := defect(row[field], kind, field in nullable):
            faults[field] = code
    return faults


def strict_index(rows, fields, keys, nullable):
    """Reject the entire reference if even one record cannot be trusted."""
    index = {}
    for row in rows:
        if inspect_record(row, fields, nullable):
            raise ValueError("Invalid reference record")
        key = tuple(row[k] for k in keys)
        if key in index:
            raise ValueError("Duplicate reference key")
        index[key] = row
    if not index:
        raise ValueError("Empty reference")
    return index


def numeric_cast(value, kind, expected):
    """Return a number only for exact conversions that agree with the source."""
    if (
        not isinstance(value, str)
        or kind not in ("integer", "number")
        or expected is None
    ):
        return None
    if not re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?", value):
        return None
    try:
        val = Decimal(value)
        if val != Decimal(str(expected)):
            return None
        number = int(val) if kind == "integer" else float(val)
        if number == expected and Decimal(str(number)) == val:
            return number
    except (ValueError, InvalidOperation, OverflowError):
        pass
    return None


def reconcile(contract, rows, reference=None):
    """Return a redacted report and either a verified full partition or None."""
    fields, keys, nullable = validate_contract(contract)
    if len(rows) > LIMIT or (reference is not None and len(reference) > LIMIT):
        raise ValueError("Partition exceeds the row limit")
    events = defaultdict(list)
    blocked = set()
    fixes = Counter()
    source = None
    if reference is None:
        events["unverified"].append((None, None))
    else:
        try:
            source = strict_index(reference, fields, keys, nullable)
        except ValueError:
            events["invalid_reference"].append((None, None))

    groups = defaultdict(list)
    for i, row in enumerate(rows, 1):
        faults = inspect_record(row, fields, nullable)
        for field, code in faults.items():
            events[code].append((i, field))
        if None in faults:
            blocked.add(i)
        if not isinstance(row, dict) or set(keys).intersection(faults):
            events["invalid_key"].append((i, None))
            blocked.add(i)
            continue
        key = tuple(row[k] for k in keys)
        groups[key].append((i, row, faults))

    candidate = {}
    for key, records in groups.items():
        i, row, faults = records[0]
        if len(records) > 1:
            canonical = json.dumps(row, sort_keys=True)
            if any(
                json.dumps(other, sort_keys=True) != canonical
                for _, other, _ in records[1:]
            ):
                events["key_conflict"].append((i, None))
                blocked.update(n for n, _, _ in records)
                continue
            events["duplicate"].extend((n, None) for n, _, _ in records[1:])
            fixes["deduplicate"] += len(records) - 1
        if source is None:
            if faults:
                blocked.update(n for n, _, _ in records)
            continue
        if key not in source:
            events["extra_rows"].append((i, None))
            blocked.update(n for n, _, _ in records)
            continue
        expected = source[key]
        repaired = row.copy()
        for name, kind in fields.items():
            if name in faults:
                number = numeric_cast(row.get(name), kind, expected[name])
                repaired[name] = number if number is not None else expected[name]
                fixes["cast" if number is not None else "restore_field"] += 1
            elif row[name] != expected[name]:
                events["value_mismatch"].append((i, name))
                blocked.update(n for n, _, _ in records)
        candidate[key] = repaired

    if source is not None and "invalid_key" not in events:
        for key in source:
            if key not in groups:
                events["dropped_rows"].append((None, None))
                candidate[key] = source[key].copy()
                fixes["replay"] += 1

    staged = None
    if source is not None and not blocked:
        # Re-run contract validation without relying on any preliminary counters.
        result = [candidate[key] for key in source]
        if strict_index(result, fields, keys, nullable) != source:
            raise RuntimeError("Post-repair reconciliation failed")
        staged = result

    findings = []
    for code, items in sorted(events.items()):
        findings.append(
            {
                "code": code,
                "count": len(items),
                "fields": sorted({f for _, f in items if f}),
                "sample_lines": sorted({i for i, _ in items if i})[:10],
            }
        )
    return {
        "status": "verified" if staged is not None else "hold",
        "source_rows": len(reference) if reference is not None else None,
        "input_rows": len(rows),
        "verified_rows": len(staged) if staged is not None else 0,
        "quarantine_lines": sorted(blocked),
        "planned_repairs": dict(fixes),
        "findings": findings,
    }, staged


def routes(report):
    items = []
    for event in report["findings"]:
        detail = f"Occurrences · {event['count']}."
        if event["fields"]:
            detail += " Fields · " + ", ".join(event["fields"]) + "."
        if event["sample_lines"]:
            detail += (
                " Example input lines · "
                + ", ".join(map(str, event["sample_lines"]))
                + "."
            )
        items.append(route(event["code"], detail))
    return sorted(items, key=lambda item: item["priority"]) or [
        route("stable", "No contract or source reconciliation violations.")
    ]


def write_result(path, report, staged, stage=False):
    path.mkdir(parents=True, exist_ok=False)
    release = stage and staged is not None
    status = (
        "Verified staging copy"
        if release
        else "Dry run"
        if staged is not None
        else "Held"
    )
    summary = (
        f"{status} · {report['input_rows']} input records · "
        f"{report['verified_rows']} verified · {len(report['quarantine_lines'])} quarantined lines."
    )
    if release:
        with (path / "staged.jsonl.partial").open("x", encoding="utf8") as out:
            for row in staged:
                out.write(json.dumps(row, sort_keys=True, allow_nan=False) + "\n")
        (path / "staged.jsonl.partial").rename(path / "staged.jsonl")
    (path / "quality.json").write_text(
        json.dumps(dict(report, staged=release), indent=2) + "\n", encoding="utf8"
    )
    write_escalation(path, routes(report), summary)
    print(summary, path)


def unique_object(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return dict(pairs)


def read_rows(file):
    rows = []
    with file.open("rb") as stream:
        for line in stream:
            if len(rows) == LIMIT:
                raise ValueError("Split input into smaller partitions")
            try:
                rows.append(
                    json.loads(line.decode("utf8"), object_pairs_hook=unique_object)
                )
            except (ValueError, RecursionError):
                rows.append(None)
    return rows


def example():
    contract = {
        "key": ["meter", "at"],
        "fields": {
            "meter": "string",
            "at": "timestamp",
            "kwh": "number",
            "samples": "integer",
        },
    }
    reference = [
        {
            "meter": "A",
            "at": f"2026-06-24T{hour:02}:00:00Z",
            "kwh": hour + 0.5,
            "samples": 12,
        }
        for hour in range(8, 16)
    ]
    dirty = [row.copy() for row in reference[:-2]]
    dirty[0]["kwh"] = None
    dirty[1]["samples"] = "12"
    dirty[2]["kwh"] = "bad unit"
    del dirty[3]["samples"]
    dirty.append(dirty[-1].copy())
    return contract, dirty, reference


def main():
    p = ArgumentParser(description=__doc__)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true")
    source.add_argument("--input", type=Path)
    p.add_argument("--contract", type=Path)
    p.add_argument("--source", type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument(
        "--stage", action="store_true", help="Write a new verified JSONL copy"
    )
    args = p.parse_args()
    if args.demo:
        if args.source or args.contract:
            p.error("Demo supplies its own contract and reference")
        params = example()
    else:
        if not args.contract:
            p.error("Supply --contract with --input")
        contract = json.loads(
            args.contract.read_text(encoding="utf8"), object_pairs_hook=unique_object
        )
        params = (
            contract,
            read_rows(args.input),
            read_rows(args.source) if args.source else None,
        )
    report, staged = reconcile(*params)
    write_result(args.out, report, staged, args.stage)
    return 2 if staged is None else 0


if __name__ == "__main__":
    raise SystemExit(main())
