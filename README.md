# WireLab · HTTP/1.1 server health

[Latest soak](https://github.com/davidfowl/wirelab/actions/runs/52216933089/attempts/1) · 2026-12-28T03:27:01Z · schedule · [`d90d202e`](https://github.com/davidfowl/wirelab/commit/d90d202e51609b3b17d9180e440b580c97b0f641) · attempt 1 · workflow **success**

[Dashboard](https://github.com/davidfowl/wirelab/tree/soak-history) · [Soak history](https://github.com/davidfowl/wirelab/blob/soak-history/history.csv) · [Soak runs](https://github.com/davidfowl/wirelab/actions/workflows/nightly-soak.yml) · [Recording status](https://github.com/davidfowl/wirelab/actions/workflows/soak-dashboard.yml) · [Limits and method](https://github.com/davidfowl/wirelab/tree/main/bench/soak)

## Latest recovery check

| Server | Soak | Periods | Checked replies | Errors | Worst p99 | Slowest GET | Peak / limit | Quiet RSS growth |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| [C#](https://github.com/davidfowl/wirelab/actions/runs/52216933089/job/161473619036) | **PASS** | 20/20 | 7,432,056 | 0 | 7.36 ms | 686.89 ms | 132.8 / 176.0 MiB | +1.27% |
| [Blood](https://github.com/davidfowl/wirelab/actions/runs/52216933089/job/161473619209) | **PASS** | 20/20 | 2,899,239 | 0 | 10.40 ms | 40.92 ms | 56.7 / 74.1 MiB | +4.74% |
| Native Rattle | [Local runs only](https://github.com/davidfowl/wirelab/tree/main/bench/soak/rattle) | — | — | — | — | — | — | — |

Each job runs 20 × 30 s on loopback. Checked replies count successful requests, excluding refusals and interrupted attempts. A pass requires all checks including shutdown. Wrong replies, any unrecovered request credit, a small GET over 2 s or quiet RSS growth above 10% fail the check. Missing evidence cannot pass.

### Quiet memory after traffic

Early growth compares the first reading with the higher of periods 2 and 3. The flag uses exact KiB. Only the comparison of the two half-run maxima counts toward the job’s growth verdict.

| Attempt | Server | First (KiB) | Max 2–3 (KiB) | Early growth | Early >10% | Half-to-half |
|---|---|---:|---:|---:|---|---:|
| [52216933089-1](https://github.com/davidfowl/wirelab/actions/runs/52216933089/attempts/1) | C# | 57,596 | 59,084 | +2.58% | No | +1.27% |
| [52216933089-1](https://github.com/davidfowl/wirelab/actions/runs/52216933089/attempts/1) | Blood | 27,596 | 27,956 | +1.30% | No | +4.74% |

## Fast checks

[Latest attempt](https://github.com/davidfowl/wirelab/actions/runs/52305917708/attempts/1) · 2026-12-28T13:34:13Z · [`288bc069`](https://github.com/davidfowl/wirelab/commit/288bc069d9040ba665ef96f6892a5adacb0c0ec3) · workflow **success** · job 139 s

| Check | Latest attempt | Step time | Last pass or failure · run start | Tested revision |
|---|---|---:|---|---|
| C# · .NET 11 | **SKIPPED** | — | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52295530827/attempts/1) · 2026-12-28 12:31 UTC | [`e72b51b0`](https://github.com/davidfowl/wirelab/commit/e72b51b0946bc5814e16567c991f85d2893ed7c0) |
| Blood · native | **SUCCESS** | 67 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52305917708/attempts/1) · 2026-12-28 13:34 UTC | [`288bc069`](https://github.com/davidfowl/wirelab/commit/288bc069d9040ba665ef96f6892a5adacb0c0ec3) |
| Rattle · rustc compatibility | **SKIPPED** | — | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52304429155/attempts/1) · 2026-12-28 13:25 UTC | [`46745ddb`](https://github.com/davidfowl/wirelab/commit/46745ddb9ee5a0425619204d75705d1ab47908e6) |
| Lean · body credit | **SUCCESS** | 4 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52305917708/attempts/1) · 2026-12-28 13:34 UTC | [`288bc069`](https://github.com/davidfowl/wirelab/commit/288bc069d9040ba665ef96f6892a5adacb0c0ec3) |
| TLC · admission | **SUCCESS** | 6 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/52305917708/attempts/1) · 2026-12-28 13:34 UTC | [`288bc069`](https://github.com/davidfowl/wirelab/commit/288bc069d9040ba665ef96f6892a5adacb0c0ec3) |

[All fast results](https://github.com/davidfowl/wirelab/blob/soak-history/checks.csv) · [Workflow runs](https://github.com/davidfowl/wirelab/actions/workflows/fast-checks.yml) · [Scope](https://github.com/davidfowl/wirelab/blob/main/docs/guide.md#fast-checks-on-main)

Skipped and missing checks provide no new evidence. The Rattle check uses rustc only. Lean and TLC check shared models. None of these checks grants release approval.

## Controls

[Latest attempt](https://github.com/davidfowl/wirelab/actions/runs/52297534556/attempts/1) · 2026-12-28T12:43:55Z · [`a83d13d3`](https://github.com/davidfowl/wirelab/commit/a83d13d3e06683b02747df11168b8d51fae8f33b) · workflow **cancelled** · no pass recorded

| Part | Result | Time |
|---|---|---:|
| [Other commands 1 of 2](https://github.com/davidfowl/wirelab/actions/runs/52297534556/job/161735990369) | **CANCELLED** | 0 min |
| [Other commands 2 of 2](https://github.com/davidfowl/wirelab/actions/runs/52297534556/job/161735990302) | **CANCELLED** | 0 min |
| [Part 1 of 4](https://github.com/davidfowl/wirelab/actions/runs/52297534556/job/161735989826) | **CANCELLED** | 0 min |
| [Part 2 of 4](https://github.com/davidfowl/wirelab/actions/runs/52297534556/job/161735990286) | **CANCELLED** | 0 min |
| [Part 3 of 4](https://github.com/davidfowl/wirelab/actions/runs/52297534556/job/161735990168) | **CANCELLED** | 0 min |
| [Part 4 of 4](https://github.com/davidfowl/wirelab/actions/runs/52297534556/job/161735990269) | **CANCELLED** | 0 min |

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

**7,432,056 served** · [vs 52050410983-1](https://github.com/davidfowl/wirelab/actions/runs/52050410983/attempts/1) · +5,676.14/s / -4.63 ms / -6.85 MiB / +1.40 pp

![C# recovery trends](csharp.svg)

### Blood

**2,899,239 served** · [vs 52050410983-1](https://github.com/davidfowl/wirelab/actions/runs/52050410983/attempts/1) · +508.80/s / -0.91 ms / -0.18 MiB / -3.90 pp

![Blood recovery trends](blood.svg)

## Recent soak attempts

[Download full history](https://github.com/davidfowl/wirelab/raw/refs/heads/soak-history/history.csv) · [All numeric samples](runs/)

| Started (UTC) | Revision | Attempt | C# | Blood | Data |
|---|---|---|---|---|---|
| 2026-12-28 03:27 | [`d90d202e`](https://github.com/davidfowl/wirelab/commit/d90d202e51609b3b17d9180e440b580c97b0f641) | [52216933089-1](https://github.com/davidfowl/wirelab/actions/runs/52216933089/attempts/1) | **PASS** | **PASS** | [JSON](runs/52216933089-1.json) |
| 2026-12-27 03:25 | [`47697598`](https://github.com/davidfowl/wirelab/commit/47697598dba412fc79d3271bf1c5633f9fdbee57) | [52050410983-1](https://github.com/davidfowl/wirelab/actions/runs/52050410983/attempts/1) | **PASS** | **PASS** | [JSON](runs/52050410983-1.json) |
| 2026-12-26 06:25 | [`02bb13d4`](https://github.com/davidfowl/wirelab/commit/02bb13d407719d31c5aa0847eb1236f6fa4a8176) | [51909024818-1](https://github.com/davidfowl/wirelab/actions/runs/51909024818/attempts/1) | **PASS** | **PASS** | [JSON](runs/51909024818-1.json) |

<details><summary>Quiet memory for previous attempts in this table</summary>

| Attempt | Server | First (KiB) | Max 2–3 (KiB) | Early growth | Early >10% | Half-to-half |
|---|---|---:|---:|---:|---|---:|
| [52050410983-1](https://github.com/davidfowl/wirelab/actions/runs/52050410983/attempts/1) | C# | 85,992 | 85,740 | -0.29% | No | -0.13% |
| [52050410983-1](https://github.com/davidfowl/wirelab/actions/runs/52050410983/attempts/1) | Blood | 25,068 | 26,096 | +4.10% | No | +8.64% |
| [51909024818-1](https://github.com/davidfowl/wirelab/actions/runs/51909024818/attempts/1) | C# | 85,612 | 85,536 | -0.09% | No | +0.51% |
| [51909024818-1](https://github.com/davidfowl/wirelab/actions/runs/51909024818/attempts/1) | Blood | 24,488 | 25,840 | +5.52% | No | +5.77% |

</details>
