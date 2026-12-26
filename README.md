# WireLab · HTTP/1.1 server health

[Latest soak](https://github.com/davidfowl/wirelab/actions/runs/51909024818/attempts/1) · 2026-12-26T06:25:59Z · workflow_dispatch · [`02bb13d4`](https://github.com/davidfowl/wirelab/commit/02bb13d407719d31c5aa0847eb1236f6fa4a8176) · attempt 1 · workflow **success**

[Dashboard](https://github.com/davidfowl/wirelab/tree/soak-history) · [Soak history](https://github.com/davidfowl/wirelab/blob/soak-history/history.csv) · [Soak runs](https://github.com/davidfowl/wirelab/actions/workflows/nightly-soak.yml) · [Recording status](https://github.com/davidfowl/wirelab/actions/workflows/soak-dashboard.yml) · [Limits and method](https://github.com/davidfowl/wirelab/tree/main/bench/soak)

## Latest recovery check

| Server | Soak | Periods | Errors | Worst p99 | Slowest GET | Peak / limit | Quiet RSS growth |
|---|---|---:|---:|---:|---:|---:|---:|
| [C#](https://github.com/davidfowl/wirelab/actions/runs/51909024818/job/160489771663) | **PASS** | 20/20 | 0 | 8.60 ms | 54.96 ms | 158.5 / 176.0 MiB | +0.51% |
| [Blood](https://github.com/davidfowl/wirelab/actions/runs/51909024818/job/160489771459) | **PASS** | 20/20 | 0 | 3.97 ms | 24.18 ms | 58.2 / 73.5 MiB | +5.77% |
| Native Rattle | [Local runs only](https://github.com/davidfowl/wirelab/tree/main/bench/soak/rattle) | — | — | — | — | — | — |

Each job runs 20 × 30 s on loopback. A pass requires all checks including shutdown. Wrong replies, any unrecovered request credit, a small GET over 2 s or quiet RSS growth above 10% fail the check. Missing evidence cannot pass.

### Quiet memory after traffic

Early growth compares the first reading with the higher of periods 2 and 3. The flag uses exact KiB. Only the comparison of the two half-run maxima counts toward the job’s growth verdict.

| Attempt | Server | First (KiB) | Max 2–3 (KiB) | Early growth | Early >10% | Half-to-half |
|---|---|---:|---:|---:|---|---:|
| [51909024818-1](https://github.com/davidfowl/wirelab/actions/runs/51909024818/attempts/1) | C# | 85,612 | 85,536 | -0.09% | No | +0.51% |
| [51909024818-1](https://github.com/davidfowl/wirelab/actions/runs/51909024818/attempts/1) | Blood | 24,488 | 25,840 | +5.52% | No | +5.77% |

## Fast checks

[Latest attempt](https://github.com/davidfowl/wirelab/actions/runs/52011335787/attempts/1) · 2026-12-26T21:29:11Z · [`f576a37d`](https://github.com/davidfowl/wirelab/commit/f576a37d309ddda5d825363e09c47109f14397fc) · workflow **success** · job 101 s

| Check | Latest attempt | Step time | Last pass or failure · run start | Tested revision |
|---|---|---:|---|---|
| C# · .NET 11 | **SUCCESS** | 16 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52011335787/attempts/1) · 2026-12-26 21:29 UTC | [`f576a37d`](https://github.com/davidfowl/wirelab/commit/f576a37d309ddda5d825363e09c47109f14397fc) |
| Blood · native | **SUCCESS** | 43 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52011335787/attempts/1) · 2026-12-26 21:29 UTC | [`f576a37d`](https://github.com/davidfowl/wirelab/commit/f576a37d309ddda5d825363e09c47109f14397fc) |
| Rattle · rustc compatibility | **SUCCESS** | 13 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52011335787/attempts/1) · 2026-12-26 21:29 UTC | [`f576a37d`](https://github.com/davidfowl/wirelab/commit/f576a37d309ddda5d825363e09c47109f14397fc) |
| Lean · body credit | **SUCCESS** | 6 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52011335787/attempts/1) · 2026-12-26 21:29 UTC | [`f576a37d`](https://github.com/davidfowl/wirelab/commit/f576a37d309ddda5d825363e09c47109f14397fc) |
| TLC · admission | **SUCCESS** | 9 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52011335787/attempts/1) · 2026-12-26 21:29 UTC | [`f576a37d`](https://github.com/davidfowl/wirelab/commit/f576a37d309ddda5d825363e09c47109f14397fc) |

[All fast results](https://github.com/davidfowl/wirelab/blob/soak-history/checks.csv) · [Workflow runs](https://github.com/davidfowl/wirelab/actions/workflows/fast-checks.yml) · [Scope](https://github.com/davidfowl/wirelab/blob/main/docs/guide.md#fast-checks-on-main)

Skipped and missing checks provide no new evidence. The Rattle check uses rustc only. Lean and TLC check shared models. None of these checks grants release approval.

## Production readiness

**All seven criteria remain open for each server.** No build qualifies for deployment.
These experiments used different development builds. A missed target
requires investigation even if a later run passes.

| Server | What happened | What would resolve it |
|---|---|---|
| C# · .NET 11 | [151 of 460 shutdowns](https://github.com/davidfowl/wirelab/blob/main/tests/server/shutdown/mixed_clock/CONTENTION.md) missed under varying CPU contention. 77 finished late, 71 returned partial replies and 3 reported results out of order. | [Trace writer 2](https://github.com/davidfowl/wirelab/issues/235) under the intended CPU limit. The [follow-up](https://github.com/davidfowl/wirelab/blob/main/tests/server/shutdown/mixed_clock/OUTCOMES.md) saw partial replies on writer 3 and left the original failure unexplained. |
| Blood | [3 of 8 launches](https://github.com/davidfowl/wirelab/tree/main/tests/server/admission/qualification) missed the busy-client target. A [hosted rerun](https://github.com/davidfowl/wirelab/actions/runs/51930535891) passed all 8. | Check 41 replies per existing client plus the waiting client's reply. Match each send to the worker's decision to keep or retire that connection. |
| Native Rattle | [Eight workers](https://github.com/davidfowl/wirelab/tree/main/bench/soak/rattle/worker_recovery/room/eight) recovered credit in 360 local waves. Quiet memory grew over 10% in 13 of 16 ordinary full-upload starts and 9 of 16 with a cap. [All 112 earlier periods](https://github.com/davidfowl/wirelab/tree/main/bench/soak/rattle/worker_recovery/fixed_length) recovered upload credit. All 20 ordinary and 16 of 20 experimental starts in that study missed memory limits. | [Track memory per worker](https://github.com/davidfowl/wirelab/issues/257) without pausing requests. Seven ordinary starts and one capped start exceeded the eight-worker peak budget. |

**Why the warmup matters.** In [four native Rattle pairs](https://github.com/davidfowl/wirelab/tree/main/bench/soak/rattle/worker_recovery/workers),
130 setup queries on fresh connections moved enough memory use into
startup to change all four growth misses to passes. Final memory stayed
within 12 KiB of the paired runs using two connections. In a separate
mixed workload all four starts missed the 10% growth limit and three
exceeded the peak allowance. Keep both cold and warm measurements.

### Evidence still needed on one build and deployment

Reviewers maintain this [release checklist](https://github.com/davidfowl/wirelab/blob/main/docs/READINESS.md#production-exit-criteria).
CI updates fast checks and soak trends separately.

| Criterion | C# · .NET 11 | Blood | Native Rattle |
|---|---|---|---|
| [HTTP/1.1 behavior](https://github.com/davidfowl/wirelab/issues/6) | Candidate profiles and cancellation | Candidate profiles and ownership | Rerun profiles and [duplex checks](https://github.com/davidfowl/wirelab/issues/175) on candidate |
| [Security and proofs](https://github.com/davidfowl/wirelab/issues/7) | Owner review on shipped build | Owner review on shipped build | Owner review on shipped build |
| [Interoperability](https://github.com/davidfowl/wirelab/issues/8) | Deployed proxy matrix | Deployed proxy matrix | [Proxy coverage](https://github.com/davidfowl/wirelab/issues/79) |
| [Resources](https://github.com/davidfowl/wirelab/issues/2) and [progress](https://github.com/davidfowl/wirelab/issues/4) | Busy clients and process limits | Scoped worker contention | Blocking worker contention |
| [Sustained performance](https://github.com/davidfowl/wirelab/issues/9) | Dedicated hosts and budgets | Dedicated hosts and budgets | Run the [native adapter](https://github.com/davidfowl/wirelab/tree/main/bench/soak/rattle) on dedicated hosts against agreed budgets |
| [Operations](https://github.com/davidfowl/wirelab/issues/10) | Drain and rollback under load | Drain and rollback under load | Drain and rollback under load |
| [Reproducibility](https://github.com/davidfowl/wirelab/issues/11) | Clean build and independent review | Clean build and independent review | Repeat the [pinned bootstrap](https://github.com/davidfowl/wirelab/issues/14) and independently review the candidate |

[Release tracker](https://github.com/davidfowl/wirelab/issues/1) ·
[Admission limits](https://github.com/davidfowl/wirelab/issues/3) ·
[Performance comparisons](https://github.com/davidfowl/wirelab/issues/5)

Qualification needs agreed traffic, hardware and limits, separate client scheduling
and server progress measurements, CPU, allocation and descriptor counts, and
repeated correct trials. Shared runners cannot establish a speed ranking.

## Changes over time

Up to 30 attempts with the latest workload profile, oldest first. Each chart uses its own scales. Rate uses 600 planned traffic seconds. Latency is the highest per-period p99 for small GETs. Growth compares the maximum quiet RSS in each half.

Changes since the previous pass use chart order (rate, p99, peak, growth in percentage points). A failed check following a pass flags a regression for investigation. Chart deltas do not grade attempts.

### C#

**6,062,512 served** · First pass

![C# recovery trends](csharp.svg)

### Blood

**9,969,776 served** · First pass

![Blood recovery trends](blood.svg)

## Recent soak attempts

[Download full history](https://github.com/davidfowl/wirelab/raw/refs/heads/soak-history/history.csv) · [All numeric samples](runs/)

| Started (UTC) | Revision | Attempt | C# | Blood | Data |
|---|---|---|---|---|---|
| 2026-12-26 06:25 | [`02bb13d4`](https://github.com/davidfowl/wirelab/commit/02bb13d407719d31c5aa0847eb1236f6fa4a8176) | [51909024818-1](https://github.com/davidfowl/wirelab/actions/runs/51909024818/attempts/1) | **PASS** | **PASS** | [JSON](runs/51909024818-1.json) |
