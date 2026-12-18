# ETL reconciliation and escalation

Use the read-only investigator to locate a suspect window. Use the reconciliation command when a trusted extract and the corresponding loaded partition are available. The language model has no write access to either system.

## Try the failure

```powershell
python -m investigator.etl --demo --out reports/check
python -m investigator.etl --demo --stage --out reports/recovered
```

The demo starts with eight hourly readings. The destination has seven rows. One extra retry masks a second missing record. Checking only the two row counts would underestimate the loss.

| Defect | How the candidate changes |
| --- | --- |
| Two missing compound keys | Replay those two records from the verified source |
| One identical retry | Keep one copy of the full record |
| One integer serialized as text | Convert only if the numeric value is represented exactly and matches the source |
| A required null, an unreadable measurement and an absent field | Restore the three fields by key from the source |

The resulting eight records must pass a second contract check and match the source by key and value. Rerunning on this candidate plans zero changes. Inspect the [dry run](examples/etl/quality.json) and [escalation draft](examples/etl/escalation.md).

## Run on a partition

Use UTF-8 JSON Lines with one object per line. Both files must describe the same completed partition, watermark, units and transformation stage. Treat the reference as an operator-approved source of truth. The program checks consistency and cannot detect a shared omission in both files.

```json
{
  "key": ["meter", "at"],
  "fields": {
    "meter": "string",
    "at": "timestamp",
    "kwh": "number",
    "samples": "integer"
  },
  "nullable": []
}
```

```powershell
python -m investigator.etl --input examples/etl/load.jsonl --contract examples/etl/contract.json --source examples/etl/source.jsonl --out reports/inspect
python -m investigator.etl --input examples/etl/load.jsonl --contract examples/etl/contract.json --source examples/etl/source.jsonl --stage --out reports/stage
python -m investigator.etl --input reports/stage/staged.jsonl --contract examples/etl/contract.json --source examples/etl/source.jsonl --out reports/recheck
```

Each invocation requires a fresh output directory. The default writes only reports. With `--stage`, a verified partition is written to a new `staged.jsonl`. Input files are never edited. Review the staged artifact before any downstream loading. Keep it private since it contains the full records.

- Supported types are `string`, `boolean`, `integer`, `number` and `timestamp`. A timestamp includes a time and an offset. Keys use strings, integers or timestamps with exact matching. Normalize timezone representations upstream. Nullable fields allow an explicit JSON null. Blank strings remain invalid.
- Unique, valid keys allow recovery of malformed non-key fields. The gate rejects ambiguous identity, conflicting duplicates, valid but different values, unrecognized columns, unexpected records, unreadable lines and missing or invalid reference snapshots. A held partition produces exit code 2 and no staging file. Run without `--source` to inspect local defects with completeness explicitly unverified.
- Each partition is limited to 100,000 records. Numbers follow Python JSON integer and floating-point semantics. Use scaled integers for exact accounting. Empty or internally duplicated reference snapshots cannot authorize recovery.
- `quality.json` lists planned actions, field and row counts, sampled input line numbers and all quarantined line numbers. Counts for cell defects refer to fields. Missing keys and duplicate retries are counted separately. Reports contain no input field values. Quarantine is a line index into the original file. A single blocking issue holds the entire candidate.

## On-call policy

Every investigation writes `escalation.md` and `escalation.json` with ownership, impact, a next action and a closure check. Priority and routing come from [local policy](investigator/escalation.py). No one is contacted by the ETL job. The incident command's explicit ticket-comment option is separate.

| Signal | Default handling |
| --- | --- |
| Missing records, unavailable windows, broken packet accounting, conflicting keys or invalid reference | P1 review by ingestion or telemetry |
| Rejections, unexplained loss, bad types, nulls or invalid identities | P2 investigation by the responsible team |
| Reduced irradiance or a dispatch restriction | P3 confirmation with operations |
| Stable control | Continue monitoring |

For the fleet, the investigator balances expected, accepted and rejected packets and compares accepted counts with production rows **per site and timestamp**. A rejected upstream packet and a downstream load omission have different remedies. A missing plant-day across both streams is flagged when the plant has a complete daily baseline. Without usable timestamps or keys, attribution is held until identity is restored. An interval count alone cannot detect a substitution within that interval. Use keyed reconciliation to detect it.

The investigator never reconstructs generated energy from packet counts. A real change in sunlight, a dispatch limit or a loss with insufficient evidence requires an operational check. None justifies rewriting historical measurements.
