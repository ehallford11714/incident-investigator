"""Routing policy shared by the investigator, offline ETL gate and model evaluation."""

import json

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


FINDINGS.update(
    {
        "null_value": (
            "Required value is null or blank",
            "Recover the missing field from the source by key. Never substitute a measured zero.",
        ),
        "type_mismatch": (
            "Value violates its declared type",
            "Check the producer schema. Accept a lossless numeric conversion only when the source agrees.",
        ),
        "invalid_time": (
            "Timestamp cannot be placed in a window",
            "Check timezone and date parsing. Recover event time from the producer.",
        ),
        "nonfinite": (
            "Non-finite numeric measurement",
            "Isolate overflow or invalid arithmetic and recover the original value.",
        ),
        "schema_drift": (
            "Columns differ from the contract",
            "Compare the producer version and field mapping. Review any new columns before release.",
        ),
        "invalid_key": (
            "Missing or invalid record identity",
            "Quarantine the row until its original identity can be established.",
        ),
        "bad_record": (
            "Unreadable input record",
            "Inspect the indicated line for encoding, duplicate field names or broken serialization.",
        ),
        "duplicate": (
            "Repeated record with identical values",
            "Collapse identical retries by the full key and check retry idempotence.",
        ),
        "key_conflict": (
            "Conflicting versions of the same key",
            "Hold the batch and resolve event ordering at the producer.",
        ),
        "dropped_rows": (
            "Expected records absent from the destination",
            "Compare extraction and load checkpoints. Replay only verified missing keys.",
        ),
        "extra_rows": (
            "Records absent from the source snapshot",
            "Check the partition boundary and the source snapshot before removing anything.",
        ),
        "value_mismatch": (
            "Source and destination disagree on a valid value",
            "Check unit conversions and transformation versions before accepting either value.",
        ),
        "invalid_reference": (
            "Source snapshot failed validation",
            "Obtain a nonempty snapshot with unique keys and contract-valid records.",
        ),
        "unverified": (
            "No source snapshot for reconciliation",
            "Provide a trusted snapshot of the same partition and watermark.",
        ),
        "packet_imbalance": (
            "Gateway packet accounting does not balance",
            "Reconcile incoming, accepted and rejected counters before replaying packets.",
        ),
        "invalid": (
            "Model diagnosis requires review",
            "Inspect the response and underlying measures. Obtain an independent assessment.",
        ),
    }
)

# Priority, responsible team and the specific condition for closing a case.
ROUTES = {
    "packet_rejection": (
        "P2",
        "Telemetry",
        "Match expected packets to accepted and rejected counts. Verify recovered samples by key.",
    ),
    "low_sunlight": (
        "P3",
        "Plant operations",
        "Confirm irradiance independently and compare normalized yield with its baseline.",
    ),
    "export_limit": (
        "P3",
        "Grid operations",
        "Match the dispatch order, site and time to the observed restriction.",
    ),
    "unexplained": (
        "P2",
        "Incident lead",
        "Document independent evidence for the loss or keep the cause open.",
    ),
    "stable": (
        "INFO",
        "Monitoring",
        "Continue monitoring at the next completed window.",
    ),
    "invalid": (
        "P2",
        "Incident lead",
        "Have a responder validate the evidence and record a disposition.",
    ),
    "coverage_gap": (
        "P2",
        "Ingestion",
        "Reconcile child keys against upstream events for the same parent cohort.",
    ),
    "missing_values": (
        "P2",
        "Data quality",
        "Recheck field validity and rerun the comparison on complete windows.",
    ),
    "missing_window": (
        "P1",
        "Ingestion",
        "Confirm that the watermark has advanced and every expected partition arrived.",
    ),
    "insufficient_history": (
        "P3",
        "Analytics",
        "Confirm enough dated observations for both windows.",
    ),
    "value_drop": (
        "P3",
        "Analytics",
        "Confirm value distribution and units by cohort.",
    ),
    "value_spike": (
        "P3",
        "Analytics",
        "Recompute the average after validating extreme measurements.",
    ),
    "volume_drop": ("P2", "Ingestion", "Reconcile unique source and destination keys."),
    "volume_spike": ("P2", "Ingestion", "Confirm unique keys and upstream growth."),
    "mixed_change": (
        "P3",
        "Analytics",
        "Reconcile the total with row volume and average value.",
    ),
    "packet_imbalance": (
        "P1",
        "Telemetry",
        "Balance expected, accepted and rejected counts for each source interval.",
    ),
}
for _code in (
    "null_value",
    "type_mismatch",
    "invalid_time",
    "nonfinite",
    "schema_drift",
    "invalid_key",
    "bad_record",
):
    ROUTES[_code] = (
        "P2",
        "Data quality",
        "Rerun the contract and verify all recovered fields against a trusted source.",
    )
for _code in (
    "duplicate",
    "key_conflict",
    "dropped_rows",
    "extra_rows",
    "value_mismatch",
    "invalid_reference",
    "unverified",
):
    ROUTES[_code] = (
        "P1"
        if _code in {"dropped_rows", "invalid_reference", "key_conflict"}
        else "P2",
        "Ingestion",
        "Confirm unique keys, full partition coverage and source-to-destination equality.",
    )


def route(code, evidence):
    """Return a draft only. Severity is policy, independent of model confidence."""
    priority, owner, verify = ROUTES[code]
    title, action = FINDINGS[code]
    return {
        "code": code,
        "title": title,
        "priority": priority,
        "owner": owner,
        "status": "monitor" if code == "stable" else "review",
        "evidence": evidence,
        "action": action
        if code != "stable"
        else "No escalation. Continue normal monitoring.",
        "verify": verify,
    }


def section(item):
    return "\n".join(
        [
            f"### {item['priority']} · {item['title']}",
            "",
            f"**{item['owner']}** · {item['status']}",
            "",
            item["evidence"],
            "",
            f"**Next step** · {item['action']}",
            "",
            f"**Close when verified** · {item['verify']}",
        ]
    )


def write_escalation(folder, items, summary):
    lines = ["# Escalation review", summary, "Local draft. No notifications sent."]
    lines.extend(section(item) for item in items)
    (folder / "escalation.md").write_text("\n\n".join(lines) + "\n", encoding="utf8")
    (folder / "escalation.json").write_text(
        json.dumps({"summary": summary, "routes": items}, indent=2, allow_nan=False)
        + "\n",
        encoding="utf8",
    )
