# WireLab · HTTP/1.1 server health

[Latest soak](https://github.com/davidfowl/wirelab/actions/runs/52478179632/attempts/1) · 2026-12-29T08:04:30Z · workflow_dispatch · [`af15bbe6`](https://github.com/davidfowl/wirelab/commit/af15bbe659fd2162aca019d2ed89b617129fe97a) · attempt 1 · workflow **success**

[Dashboard](https://github.com/davidfowl/wirelab/tree/soak-history) · [Soak history](https://github.com/davidfowl/wirelab/blob/soak-history/history.csv) · [Soak runs](https://github.com/davidfowl/wirelab/actions/workflows/nightly-soak.yml) · [Recording status](https://github.com/davidfowl/wirelab/actions/workflows/soak-dashboard.yml) · [Limits and method](https://github.com/davidfowl/wirelab/tree/main/bench/soak)

## Latest recovery check

| Server | Soak | Periods | Checked replies | Errors | Worst p99 | Slowest GET | Peak / limit | Quiet RSS growth |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| [C#](https://github.com/davidfowl/wirelab/actions/runs/52478179632/job/162345984485) | **PASS** | 20/20 | 5,980,036 | 0 | 10.61 ms | 434.19 ms | 145.3 / 176.0 MiB | +7.93% |
| [Blood](https://github.com/davidfowl/wirelab/actions/runs/52478179632/job/162345984876) | **PASS** | 20/20 | 4,714,621 | 0 | 7.32 ms | 34.17 ms | 57.2 / 74.3 MiB | +4.30% |
| Native Rattle | [Local runs only](https://github.com/davidfowl/wirelab/tree/main/bench/soak/rattle) | — | — | — | — | — | — | — |

Each job runs 20 × 30 s on loopback. Checked replies count successful requests, excluding refusals and interrupted attempts. A pass requires all checks including shutdown. Wrong replies, any unrecovered request credit, a small GET over 2 s or quiet RSS growth above 10% fail the check. Missing evidence cannot pass.

### Quiet memory after traffic

Early growth compares the first reading with the higher of periods 2 and 3. The flag uses exact KiB. Only the comparison of the two half-run maxima counts toward the job’s growth verdict.

| Attempt | Server | First (KiB) | Max 2–3 (KiB) | Early growth | Early >10% | Half-to-half |
|---|---|---:|---:|---:|---|---:|
| [52478179632-1](https://github.com/davidfowl/wirelab/actions/runs/52478179632/attempts/1) | C# | 78,276 | 83,516 | +6.69% | No | +7.93% |
| [52478179632-1](https://github.com/davidfowl/wirelab/actions/runs/52478179632/attempts/1) | Blood | 27,324 | 28,372 | +3.84% | No | +4.30% |

## Fast checks

[Latest attempt](https://github.com/davidfowl/wirelab/actions/runs/52544128595/attempts/1) · 2026-12-29T14:43:03Z · [`4884ec8d`](https://github.com/davidfowl/wirelab/commit/4884ec8d7ea6aa1abee43e13a3ea419abcecc18f) · workflow **success** · job 215 s

| Check | Latest attempt | Step time | Last pass or failure · run start | Tested revision |
|---|---|---:|---|---|
| C# · .NET 11 | **SUCCESS** | 21 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52544128595/attempts/1) · 2026-12-29 14:43 UTC | [`4884ec8d`](https://github.com/davidfowl/wirelab/commit/4884ec8d7ea6aa1abee43e13a3ea419abcecc18f) |
| Blood · native | **SUCCESS** | 80 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52544128595/attempts/1) · 2026-12-29 14:43 UTC | [`4884ec8d`](https://github.com/davidfowl/wirelab/commit/4884ec8d7ea6aa1abee43e13a3ea419abcecc18f) |
| Rattle · rustc compatibility | **SUCCESS** | 13 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52544128595/attempts/1) · 2026-12-29 14:43 UTC | [`4884ec8d`](https://github.com/davidfowl/wirelab/commit/4884ec8d7ea6aa1abee43e13a3ea419abcecc18f) |
| Lean · body credit | **SUCCESS** | 6 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52544128595/attempts/1) · 2026-12-29 14:43 UTC | [`4884ec8d`](https://github.com/davidfowl/wirelab/commit/4884ec8d7ea6aa1abee43e13a3ea419abcecc18f) |
| TLC · admission | **SUCCESS** | 9 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52544128595/attempts/1) · 2026-12-29 14:43 UTC | [`4884ec8d`](https://github.com/davidfowl/wirelab/commit/4884ec8d7ea6aa1abee43e13a3ea419abcecc18f) |

[All fast results](https://github.com/davidfowl/wirelab/blob/soak-history/checks.csv) · [Workflow runs](https://github.com/davidfowl/wirelab/actions/workflows/fast-checks.yml) · [Scope](https://github.com/davidfowl/wirelab/blob/main/docs/guide.md#fast-checks-on-main)

Skipped and missing checks provide no new evidence. The Rattle check uses rustc only. Lean and TLC check shared models. None of these checks grants release approval.

## Controls

[Latest attempt](https://github.com/davidfowl/wirelab/actions/runs/52543728045/attempts/1) · 2026-12-29T14:40:50Z · [`c102bad8`](https://github.com/davidfowl/wirelab/commit/c102bad8ac3f3e936848fbb277eb4f09db2c8b7b) · workflow **success** · last pass [`c102bad8`](https://github.com/davidfowl/wirelab/actions/runs/52543728045/attempts/1), 2026-12-29

| Part | Result | Time |
|---|---|---:|
| [Other commands 1 of 2](https://github.com/davidfowl/wirelab/actions/runs/52543728045/job/162567891375) | **SUCCESS** | 30 min |
| [Other commands 2 of 2](https://github.com/davidfowl/wirelab/actions/runs/52543728045/job/162567891831) | **SUCCESS** | 60 min |
| [Part 1 of 4](https://github.com/davidfowl/wirelab/actions/runs/52543728045/job/162567891793) | **SUCCESS** | 62 min |
| [Part 2 of 4](https://github.com/davidfowl/wirelab/actions/runs/52543728045/job/162567891769) | **SUCCESS** | 69 min |
| [Part 3 of 4](https://github.com/davidfowl/wirelab/actions/runs/52543728045/job/162567891745) | **SUCCESS** | 66 min |
| [Part 4 of 4](https://github.com/davidfowl/wirelab/actions/runs/52543728045/job/162567892044) | **SUCCESS** | 71 min |

Each control breaks a server on purpose and expects a test to notice. The run page names what failed and what it left out. Controls of the native Rattle build are among those left out.

## Production readiness

**All three public servers passed the shared protocol suite on development builds.**
The results below come from different revisions and environments. Read each
row against the [release checklist](https://github.com/davidfowl/wirelab/blob/main/docs/READINESS.md#production-exit-criteria)
for one build and deployment.

| Criterion | Demonstrated so far | Still needed for release |
|---|---|---|
| [HTTP/1.1 behavior](https://github.com/davidfowl/wirelab/issues/6) | [Each server passed](https://github.com/davidfowl/wirelab/blob/a11ec306f6d494d06eb871452ac596a6a53cc766/docs/READINESS.md#what-has-passed-so-far) 374 loopback schedules, 48 request reader schedules and 3,486 protocol handoffs. | Rerun the public profiles on the candidate. Check C# cancellation, Blood ownership and [native Rattle duplex behavior](https://github.com/davidfowl/wirelab/issues/175). |
| [Security and proofs](https://github.com/davidfowl/wirelab/issues/7) | [Lean relates three framing decisions](https://github.com/davidfowl/wirelab/blob/a11ec306f6d494d06eb871452ac596a6a53cc766/evidence/BLOOD-IR.md) given the same classified tokens in order. | Owners must review the shipped readers, writers and proof assumptions for each server. The theorem assumes the tokens are correct. |
| [Interoperability](https://github.com/davidfowl/wirelab/issues/8) | [All nine client/server pairs](https://github.com/davidfowl/wirelab/tree/a11ec306f6d494d06eb871452ac596a6a53cc766/comparison/connect) completed three exchanges through nginx CONNECT with compatibility enabled. All nine refused the tunnel by default. | Run the deployed proxy matrix for each candidate, including [native Rattle](https://github.com/davidfowl/wirelab/issues/79). |
| [Resources and progress](https://github.com/davidfowl/wirelab/issues/4) | [Blood and Rattle](https://github.com/davidfowl/wirelab/blob/a11ec306f6d494d06eb871452ac596a6a53cc766/spec/CONNECTIONS.md#who-waits-for-a-quiet-connection) served 320 connections on eight workers. Both default to 512 slots. | Bound process memory and queues across connections. Verify busy clients in C#, [reuse under pressure in Blood](https://github.com/davidfowl/wirelab/issues/303) and [slow requests in both worker pools](https://github.com/davidfowl/wirelab/issues/291). |
| [Sustained performance](https://github.com/davidfowl/wirelab/issues/9) | [C# and Blood](https://github.com/davidfowl/wirelab/actions/runs/52050410983/attempts/1) each passed 20 loopback periods on 47697598. [Native Rattle](https://github.com/davidfowl/wirelab/tree/a11ec306f6d494d06eb871452ac596a6a53cc766/bench/soak/rattle/worker_recovery/progress) completed 2,880 GETs during six paused uploads per wave. The experimental guard missed the memory growth limit in all eight held starts. | Resolve recovery misses. Qualify all three on dedicated hosts against agreed budgets with separate client and server clocks. |
| [Operations](https://github.com/davidfowl/wirelab/issues/10) | [All 120 queued probes](https://github.com/davidfowl/wirelab/tree/a11ec306f6d494d06eb871452ac596a6a53cc766/bench/rollout/receipts) reached the right replacement. Seven of 3,051 ordinary new connections missed a first reply. | Account for each first reply and application effect through drain, restart and rollback under load. |
| [Reproducibility](https://github.com/davidfowl/wirelab/issues/11) | C# and Blood were rebuilt for the shared suite. Rattle reused development binaries. [Rattle compiler stages 4 and 5 matched](https://github.com/davidfowl/wirelab/blob/a11ec306f6d494d06eb871452ac596a6a53cc766/evidence/rattle-bootstrap.log) after two resumptions. | Independently review clean builds and artifact hashes for each candidate. Repeat the [pinned Rattle bootstrap](https://github.com/davidfowl/wirelab/issues/14) without interruption. |

**No build qualifies for deployment.** All seven criteria remain open for
candidate sign-off. Each needs evidence on the same build and deployment.

### Failures to resolve

A passing repeat does not explain a previous miss.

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

**5,980,036 served** · [vs 52441617119-1](https://github.com/davidfowl/wirelab/actions/runs/52441617119/attempts/1) · -3,924.03/s / +4.22 ms / +18.38 MiB / +9.67 pp

![C# recovery trends](csharp.svg)

### Blood

**4,714,621 served** · [vs 52441617119-1](https://github.com/davidfowl/wirelab/actions/runs/52441617119/attempts/1) · +2,344.05/s / -1.79 ms / +0.27 MiB / +2.27 pp

![Blood recovery trends](blood.svg)

## Recent soak attempts

[Download full history](https://github.com/davidfowl/wirelab/raw/refs/heads/soak-history/history.csv) · [All numeric samples](runs/)

| Started (UTC) | Revision | Attempt | C# | Blood | Data |
|---|---|---|---|---|---|
| 2026-12-29 08:04 | [`af15bbe6`](https://github.com/davidfowl/wirelab/commit/af15bbe659fd2162aca019d2ed89b617129fe97a) | [52478179632-1](https://github.com/davidfowl/wirelab/actions/runs/52478179632/attempts/1) | **PASS** | **PASS** | [JSON](runs/52478179632-1.json) |
| 2026-12-29 08:04 | [`cec51455`](https://github.com/davidfowl/wirelab/commit/cec514550be40142c5a00a9c6d650934c4262e61) | [52478124111-1](https://github.com/davidfowl/wirelab/actions/runs/52478124111/attempts/1) | **INCOMPLETE** · missing or expired CSV | **INCOMPLETE** · missing or expired CSV | [JSON](runs/52478124111-1.json) |
| 2026-12-29 03:31 | [`1dbbf6eb`](https://github.com/davidfowl/wirelab/commit/1dbbf6eb916eb2ba34a3e7803844c1289b689a15) | [52441617119-1](https://github.com/davidfowl/wirelab/actions/runs/52441617119/attempts/1) | **PASS** | **PASS** | [JSON](runs/52441617119-1.json) |
| 2026-12-28 03:27 | [`d90d202e`](https://github.com/davidfowl/wirelab/commit/d90d202e51609b3b17d9180e440b580c97b0f641) | [52216933089-1](https://github.com/davidfowl/wirelab/actions/runs/52216933089/attempts/1) | **PASS** | **PASS** | [JSON](runs/52216933089-1.json) |
| 2026-12-27 03:25 | [`47697598`](https://github.com/davidfowl/wirelab/commit/47697598dba412fc79d3271bf1c5633f9fdbee57) | [52050410983-1](https://github.com/davidfowl/wirelab/actions/runs/52050410983/attempts/1) | **PASS** | **PASS** | [JSON](runs/52050410983-1.json) |
| 2026-12-26 06:25 | [`02bb13d4`](https://github.com/davidfowl/wirelab/commit/02bb13d407719d31c5aa0847eb1236f6fa4a8176) | [51909024818-1](https://github.com/davidfowl/wirelab/actions/runs/51909024818/attempts/1) | **PASS** | **PASS** | [JSON](runs/51909024818-1.json) |

<details><summary>Quiet memory for previous attempts in this table</summary>

| Attempt | Server | First (KiB) | Max 2–3 (KiB) | Early growth | Early >10% | Half-to-half |
|---|---|---:|---:|---:|---|---:|
| [52478124111-1](https://github.com/davidfowl/wirelab/actions/runs/52478124111/attempts/1) | C# | Unavailable | — | — | — | — |
| [52478124111-1](https://github.com/davidfowl/wirelab/actions/runs/52478124111/attempts/1) | Blood | Unavailable | — | — | — | — |
| [52441617119-1](https://github.com/davidfowl/wirelab/actions/runs/52441617119/attempts/1) | C# | 60,768 | 59,640 | -1.86% | No | -1.75% |
| [52441617119-1](https://github.com/davidfowl/wirelab/actions/runs/52441617119/attempts/1) | Blood | 27,160 | 28,040 | +3.24% | No | +2.03% |
| [52216933089-1](https://github.com/davidfowl/wirelab/actions/runs/52216933089/attempts/1) | C# | 57,596 | 59,084 | +2.58% | No | +1.27% |
| [52216933089-1](https://github.com/davidfowl/wirelab/actions/runs/52216933089/attempts/1) | Blood | 27,596 | 27,956 | +1.30% | No | +4.74% |
| [52050410983-1](https://github.com/davidfowl/wirelab/actions/runs/52050410983/attempts/1) | C# | 85,992 | 85,740 | -0.29% | No | -0.13% |
| [52050410983-1](https://github.com/davidfowl/wirelab/actions/runs/52050410983/attempts/1) | Blood | 25,068 | 26,096 | +4.10% | No | +8.64% |
| [51909024818-1](https://github.com/davidfowl/wirelab/actions/runs/51909024818/attempts/1) | C# | 85,612 | 85,536 | -0.09% | No | +0.51% |
| [51909024818-1](https://github.com/davidfowl/wirelab/actions/runs/51909024818/attempts/1) | Blood | 24,488 | 25,840 | +5.52% | No | +5.77% |

</details>
