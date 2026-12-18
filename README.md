# Incident Investigator

A local agent that investigates changes in operational data. Give it a question, a ticket ID or an alert email. It discovers available metrics, checks competing explanations and writes an incident report with the exact read-only queries behind each finding.

[Sample investigation](examples/solar/report.md) · [Evidence JSON](examples/solar/evidence.json) · [Benchmark results](examples/benchmark.json) · [Connection guide](INTEGRATIONS.md)

## A mystery in the solar fleet

> Recorded production is down across the fleet. Which site changed, and why?

Four fictional plants report energy, irradiance, packet delivery, export limits and software deployments independently. In the default simulation the weekly fleet total drops about 14%. One plant, RIDGE, accounts for most of that change. Its recorded energy falls 57% starting June 23.

The interesting clue is the number of readings. RIDGE expected 840 packets and accepted 360. All 480 missing readings are accounted for by gateway rejections. Irradiance barely changed and the export limit stayed steady. A second plant received the same parser build without a similar drop.

**Decision** — reconcile the rejection queue with buffered meter readings before dispatching a repair crew. The missing packets establish a reporting gap. Actual generation during that gap remains unknown.

## Run the demo

Use Python 3.12. The default demo creates a temporary SQLite database and discards it after the run. The offline path works without a GPU, network, email account or API key once dependencies are installed.

```powershell
python -m venv .runtime
.\.runtime\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m investigator demo --offline
```

On Windows, double-click `Start-Demo.cmd` after setup to run the offline example and open its HTML report. On macOS or Linux, use `source .runtime/bin/activate` for the activation step. Each investigation gets a directory under `reports/`. Open `report.html` for a chart and expandable queries, `report.md` for the incident narrative, or `evidence.json` for the measurements and decision trace.

### Run the local AI agent

Install [Ollama](https://ollama.com/) and start its local service. Use [Qwen3.8-27B](https://huggingface.co/Qwen/Qwen3.8-27B) for planning and review. The optional embedding model adds semantic retrieval.

```powershell
ollama pull qwen3.8:27b
ollama pull nomic-embed-text
python -m investigator demo --embed
```

Without `--embed`, the agent uses lexical retrieval. Use `--model` to select another local Ollama model that supports JSON responses. A failed model call stops the AI run. Use `--offline` to explicitly run the rules alone.

## Recover an incomplete data load

The sample pipeline contains a null, a type change, an unreadable value, a missing field, a duplicate and two dropped readings. Check the [ETL guide](ETL.md) and [escalation example](examples/etl/escalation.md).

```powershell
python -m investigator.etl --demo --out reports/check
python -m investigator.etl --demo --stage --out reports/stage
```

The first command produces a recovery plan. The second writes a fresh staging copy after independent key and value reconciliation. Ambiguous records hold the batch. Each investigation also produces Markdown and JSON escalation drafts with an owner, severity, evidence and closure criteria.

## How the investigation works

1. **Discover** available numeric measures, row counts, timestamps and single-column foreign keys. A table without its own timestamp can use one related parent clock. Review the chosen clock in the evidence.
2. **Retrieve and plan** with TF-IDF and optional Nomic embeddings. DSPy asks the local model to choose from a bounded catalog. The first measurements inform a second decision about the comparison metric and runbook search. An invalid choice falls back to the highest-ranked eligible option and leaves a note.
3. **Verify the queries** against an in-memory schema with dummy rows. A restricted relational compiler accepts scans, projections, equality joins and a hard limit. The model has no SQL tool. PostgreSQL runs in a read-only, repeatable-read transaction. SQLite uses a read-only connection and query-only mode.
4. **Measure** changes in volume, average and total over adjacent windows. When the fleet schema is present, the energy investigation ranks plant losses, estimates onset and checks gateway accounting, weather, dispatch and rollouts. Other schemas receive the general comparisons. See [how to extend the checks](INTEGRATIONS.md#adding-a-domain).
5. **Review** retrieved Markdown runbooks. DSPy selects a guide and suggests a question. Measured facts, evidence IDs and the incident classification come from code. The two-series contrast compares daily totals after indexing each baseline to 100. Correlation and differences in changes are descriptive. Neither establishes causality.

## Reproduce the checks

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
python benchmark.py
python verify_postgres.py "C:\Program Files\PostgreSQL\18\bin" --ai --out reports/postgres-demo
```

The PostgreSQL check uses a temporary, password-protected server bound to loopback. It seeds a new database and verifies the report using a separate SELECT-only login. Choose a new output directory for every invocation. Omit `--ai` for a database-only check. The script requires local PostgreSQL binaries and runs independently of any configured database.

| Test | Scope | Result |
| --- | --- | --- |
| Injected incident regression suite | 100 SQLite simulations, five scenarios, 20 seeds each | 100 matched the expected pattern, plant and first affected day |
| Stable controls | 20 simulations in the same suite | 0 false alerts |

The [AI example](examples/solar/report.md) is a separate end-to-end PostgreSQL test. The local model chose production energy, requested expected packet volume as a reference and selected the solar playbook. Eight validated queries located the right plant and onset. Qwen3.8-27B (Q4_K_M, 8,192-token context) and Nomic Embed Text both ran fully on a 24 GB RTX 5090 Laptop GPU. This is one verified case.

The synthetic scenarios cover packet rejection, lower sunlight, export limits, unexplained losses and stable operation. The benchmark tests deterministic rules on cases produced by the same simulator. It does not estimate model accuracy on real incidents. The scorer keeps the hidden injection key outside the investigation. Try `python -m investigator demo --offline --case unexplained --seed 42` to see the system withhold a specific explanation.

## Boundaries

- Default windows cover seven days each. Configured sources end on the previous completed UTC day. Use `--end YYYY-MM-DD` for historical data. Absent dates count as zero. Check data completeness before acting.
- Each plan reads up to 100,000 source rows plus an overflow sentinel. Oversized results fail explicitly. Use curated reporting tables for larger sources. All windows are aggregated locally.
- The general detector flags a 20% change. The fleet check uses a 20% localized threshold and marks the first day below 70% of that site's previous daily mean. Simultaneous incidents may require manual review.
- Reports include schema names, generated SQL and aggregates. Keep them private unless they are safe to share. Real reports, credentials, local databases and input mail are ignored by Git.
- Ticket and inbox examples use local mocks in the test suite. There are no live credentials in this project. See [integration setup](INTEGRATIONS.md).
