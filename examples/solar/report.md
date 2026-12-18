# Incident review · production.energy_kwh

Synthetic scenario

**Gateway rejections explain missing measurements**

Baseline 2026-06-15 through 2026-06-21. Comparison 2026-06-22 through 2026-06-28.

## Observed changes

| Evidence | Measure | Baseline | Comparison | Change |
|---|---|---:|---:|---:|
| E1 · production.energy_kwh | rows | 3,360 | 2,880 | -14.3% |
| E1 · production.energy_kwh | total | 221,267.13 | 190,786.78 | -13.8% |
| E1 · production.energy_kwh | average | 65.85 | 66.25 | +0.6% |
| E2 · gateway.expected_packets | rows | 280 | 280 | +0.0% |
| E2 · gateway.expected_packets | total | 3,360 | 3,360 | +0.0% |
| E2 · gateway.expected_packets | average | 12 | 12 | +0.0% |

## Plant comparison

| Plant | Previous kWh | Current kWh | Change |
|---|---:|---:|---:|
| CEDAR | 55,552.8 | 55,346.2 | -0.4% |
| LYNX | 55,458.8 | 55,518.2 | +0.1% |
| OPAL | 55,103.2 | 56,171.3 | +1.9% |
| RIDGE | 55,152.4 | 23,751.0 | -56.9% |

The largest proportional loss was at **RIDGE** (E1).

The first comparison day below 70% of the prior daily mean was **2026-06-23**.

Average irradiance changed by +0.6% (E3).

Average export limit changed by +0.0% (E7).

Packets expected during the comparison period · 840 (E5).

Packets accepted during the comparison period · 360 (E6).

Packets rejected during the comparison period · 480 (E4).

Accepted packets match the number of recorded production samples. Rejected packets account for the entire gap against expected volume. Actual generation during those gaps is unknown.

Build 204 reached CEDAR on 2026-06-19 (E8). Recorded energy changed by -0.4%.

Build 204 reached RIDGE on 2026-06-23 (E8). Recorded energy changed by -56.9%.

Timing alone cannot establish that a deployment caused the incident.

## Interpretation

Reconcile the rejected payloads with the meter buffer and replay a sample offline before recovering the gap.

With both baseline daily totals indexed to 100, the difference in changes was -13.78 points. Daily Pearson correlation was n/a (E1 and E2).

This is descriptive evidence. A causal effect has not been established.
The alert rules use a 20% change threshold. Missing dates count as zero activity. A parent timestamp approximates event time when a child has no date.

Selected runbook · solar.md

### Suggested question for review

Do the gateway rejection logs for the RIDGE site show a corresponding increase in dropped packets during the period of reduced energy production?

## Evidence trail

**E1** · production.energy_kwh · 12960 rows read · 0 unusable dates · sandbox passed

~~~sql
SELECT "production"."observed_at" AS "event_time", "production"."energy_kwh" AS "amount", "production"."plant_code" AS "slice_key" FROM "production" AS "production"  LIMIT 100001
~~~

**E2** · gateway.expected_packets · 1120 rows read · 0 unusable dates · sandbox passed

~~~sql
SELECT "gateway"."received_at" AS "event_time", "gateway"."expected_packets" AS "amount" FROM "gateway" AS "gateway"  LIMIT 100001
~~~

**E3** · weather.irradiance_wm2 · 1120 rows read · sandbox passed

~~~sql
SELECT "weather"."measured_at" AS "event_time", "weather"."irradiance_wm2" AS "amount", "weather"."plant_code" AS "slice_key" FROM "weather" AS "weather"  LIMIT 100001
~~~

**E4** · gateway.rejected_packets · 1120 rows read · sandbox passed

~~~sql
SELECT "gateway"."received_at" AS "event_time", "gateway"."rejected_packets" AS "amount", "gateway"."plant_code" AS "slice_key" FROM "gateway" AS "gateway"  LIMIT 100001
~~~

**E5** · gateway.expected_packets · 1120 rows read · sandbox passed

~~~sql
SELECT "gateway"."received_at" AS "event_time", "gateway"."expected_packets" AS "amount", "gateway"."plant_code" AS "slice_key" FROM "gateway" AS "gateway"  LIMIT 100001
~~~

**E6** · gateway.accepted_packets · 1120 rows read · sandbox passed

~~~sql
SELECT "gateway"."received_at" AS "event_time", "gateway"."accepted_packets" AS "amount", "gateway"."plant_code" AS "slice_key" FROM "gateway" AS "gateway"  LIMIT 100001
~~~

**E7** · dispatch.export_limit_pct · 1120 rows read · sandbox passed

~~~sql
SELECT "dispatch"."effective_at" AS "event_time", "dispatch"."export_limit_pct" AS "amount", "dispatch"."plant_code" AS "slice_key" FROM "dispatch" AS "dispatch"  LIMIT 100001
~~~

**E8** · rollout.parser_build · 6 rows read · sandbox passed

~~~sql
SELECT "rollout"."deployed_at" AS "event_time", "rollout"."parser_build" AS "amount", "rollout"."plant_code" AS "slice_key" FROM "rollout" AS "rollout"  LIMIT 100001
~~~

Planner · qwen3.8:27b  |  Retrieval · TF-IDF + nomic-embed-text
