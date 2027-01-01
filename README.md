# WireLab · HTTP/1.1 server health

[Last hosted soak](https://github.com/davidfowl/wirelab/actions/runs/53082141269/attempts/1) · 2027-01-01T03:27:03Z · schedule · [`b1b69643`](https://github.com/davidfowl/wirelab/commit/b1b69643d129f9cb1a97973e4bb456e06a5f1bd6) · attempt 1 · workflow **success**

[Dashboard](https://github.com/davidfowl/wirelab/tree/soak-history) · [Soak history](https://github.com/davidfowl/wirelab/blob/soak-history/history.csv) · [Azure workloads](https://github.com/davidfowl/wirelab/tree/main/scripts/azure) · [Recording status](https://github.com/davidfowl/wirelab/actions/workflows/soak-dashboard.yml) · [Limits and method](https://github.com/davidfowl/wirelab/tree/main/bench/soak)

## Historical hosted recovery check

| Server | Soak | Periods | Checked replies | Errors | Worst p99 | Slowest GET | Peak / limit | Quiet RSS growth |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| [C#](https://github.com/davidfowl/wirelab/actions/runs/53082141269/job/164374158736) | **PASS** | 20/20 | 3,661,276 | 0 | 15.47 ms | 662.42 ms | 146.9 / 176.0 MiB | +1.53% |
| [Blood](https://github.com/davidfowl/wirelab/actions/runs/53082141269/job/164374158450) | **PASS** | 20/20 | 2,519,754 | 0 | 11.74 ms | 57.14 ms | 57.8 / 74.1 MiB | +4.00% |
| Native Rattle | [Separate runs](https://github.com/davidfowl/wirelab/tree/main/bench/soak/rattle) | — | — | — | — | — | — | — |

Each job runs 20 × 30 s on loopback. Checked replies count successful requests, excluding refusals and interrupted attempts. A pass requires all checks including shutdown. Wrong replies, any unrecovered request credit, a small GET over 2 s or quiet RSS growth above 10% fail the check. Missing evidence cannot pass.

### Active time and client progress

| Server | Elapsed | Server CPU | Driver CPU | Fewest replies per steady client in any period |
|---|---:|---:|---:|---:|
| C# | 601.82 s | 1579.58 s | 484.50 s | 8109 |
| Blood | 604.74 s | 1729.06 s | 341.70 s | 6066 |

Times include outstanding work and exclude recovery pauses. CPU sums all threads in each process. Steady clients may reconnect. Earlier attempts lack these measurements.

### Quiet memory after traffic

Early growth compares the first reading with the higher of periods 2 and 3. The flag uses exact KiB. Only the comparison of the two half-run maxima counts toward the job’s growth verdict.

| Attempt | Server | First (KiB) | Max 2–3 (KiB) | Early growth | Early >10% | Half-to-half |
|---|---|---:|---:|---:|---|---:|
| [53082141269-1](https://github.com/davidfowl/wirelab/actions/runs/53082141269/attempts/1) | C# | 75,612 | 76,912 | +1.72% | No | +1.53% |
| [53082141269-1](https://github.com/davidfowl/wirelab/actions/runs/53082141269/attempts/1) | Blood | 26,700 | 27,156 | +1.71% | No | +4.00% |

## Fast checks

[Latest attempt](https://github.com/davidfowl/wirelab/actions/runs/53203981691/attempts/1) · 2027-01-01T21:42:15Z · [`c2e31850`](https://github.com/davidfowl/wirelab/commit/c2e31850bea9313fd24fbd6b6a0c4265fac45a82) · workflow **success** · job 207 s

| Check | Latest attempt | Step time | Last pass or failure · run start | Tested revision |
|---|---|---:|---|---|
| C# · .NET 11 | **SUCCESS** | 15 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/53203981691/attempts/1) · 2027-01-01 21:42 UTC | [`c2e31850`](https://github.com/davidfowl/wirelab/commit/c2e31850bea9313fd24fbd6b6a0c4265fac45a82) |
| Blood · native | **SUCCESS** | 82 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/53203981691/attempts/1) · 2027-01-01 21:42 UTC | [`c2e31850`](https://github.com/davidfowl/wirelab/commit/c2e31850bea9313fd24fbd6b6a0c4265fac45a82) |
| Rattle · rustc compatibility | **SUCCESS** | 18 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/53203981691/attempts/1) · 2027-01-01 21:42 UTC | [`c2e31850`](https://github.com/davidfowl/wirelab/commit/c2e31850bea9313fd24fbd6b6a0c4265fac45a82) |
| Lean · body credit | **SUCCESS** | 4 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/53203981691/attempts/1) · 2027-01-01 21:42 UTC | [`c2e31850`](https://github.com/davidfowl/wirelab/commit/c2e31850bea9313fd24fbd6b6a0c4265fac45a82) |
| TLC · admission | **SUCCESS** | 7 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/53203981691/attempts/1) · 2027-01-01 21:42 UTC | [`c2e31850`](https://github.com/davidfowl/wirelab/commit/c2e31850bea9313fd24fbd6b6a0c4265fac45a82) |

[All fast results](https://github.com/davidfowl/wirelab/blob/soak-history/checks.csv) · [Workflow runs](https://github.com/davidfowl/wirelab/actions/workflows/fast-checks.yml) · [Scope](https://github.com/davidfowl/wirelab/blob/main/docs/guide.md#fast-checks-on-main)

Skipped and missing checks provide no new evidence. The Rattle check uses rustc only. Lean and TLC check shared models. None of these checks grants release approval.

## Controls

[Latest attempt](https://github.com/davidfowl/wirelab/actions/runs/53110662630/attempts/1) · 2027-01-01T08:04:42Z · [`17dc623b`](https://github.com/davidfowl/wirelab/commit/17dc623b2c3d27b1de9788cca6ca2543c72ca5c8) · workflow **success** · last pass [`17dc623b`](https://github.com/davidfowl/wirelab/actions/runs/53110662630/attempts/1), 2027-01-01

| Part | Result | Time |
|---|---|---:|
| [Other commands 1 of 2](https://github.com/davidfowl/wirelab/actions/runs/53110662630/job/164463643083) | **SUCCESS** | 32 min |
| [Other commands 2 of 2](https://github.com/davidfowl/wirelab/actions/runs/53110662630/job/164463643064) | **SUCCESS** | 57 min |
| [Part 1 of 4](https://github.com/davidfowl/wirelab/actions/runs/53110662630/job/164463643286) | **SUCCESS** | 58 min |
| [Part 2 of 4](https://github.com/davidfowl/wirelab/actions/runs/53110662630/job/164463643065) | **SUCCESS** | 60 min |
| [Part 3 of 4](https://github.com/davidfowl/wirelab/actions/runs/53110662630/job/164463642818) | **SUCCESS** | 69 min |
| [Part 4 of 4](https://github.com/davidfowl/wirelab/actions/runs/53110662630/job/164463643139) | **SUCCESS** | 83 min |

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

**3,661,276 served** · First pass

![C# recovery trends](csharp.svg)

### Blood

**2,519,754 served** · First pass

![Blood recovery trends](blood.svg)

## Recent soak attempts

[Download full history](https://github.com/davidfowl/wirelab/raw/refs/heads/soak-history/history.csv) · [All numeric samples](runs/)

| Started (UTC) | Revision | Attempt | C# | Blood | Data |
|---|---|---|---|---|---|
| 2027-01-01 03:27 | [`b1b69643`](https://github.com/davidfowl/wirelab/commit/b1b69643d129f9cb1a97973e4bb456e06a5f1bd6) | [53082141269-1](https://github.com/davidfowl/wirelab/actions/runs/53082141269/attempts/1) | **PASS** | **PASS** | [JSON](runs/53082141269-1.json) |
| 2026-12-31 03:25 | [`9dd3c8a2`](https://github.com/davidfowl/wirelab/commit/9dd3c8a2276ecd21be76d2f26a9a91d0741226cb) | [52893695943-1](https://github.com/davidfowl/wirelab/actions/runs/52893695943/attempts/1) | **PASS** | **PASS** | [JSON](runs/52893695943-1.json) |
| 2026-12-30 03:25 | [`bba2c012`](https://github.com/davidfowl/wirelab/commit/bba2c0121d0f9303ba97e31b36b72f29918dc8f6) | [52670744334-1](https://github.com/davidfowl/wirelab/actions/runs/52670744334/attempts/1) | **PASS** | **PASS** | [JSON](runs/52670744334-1.json) |
| 2026-12-29 08:04 | [`af15bbe6`](https://github.com/davidfowl/wirelab/commit/af15bbe659fd2162aca019d2ed89b617129fe97a) | [52478179632-1](https://github.com/davidfowl/wirelab/actions/runs/52478179632/attempts/1) | **PASS** | **PASS** | [JSON](runs/52478179632-1.json) |
| 2026-12-29 08:04 | [`cec51455`](https://github.com/davidfowl/wirelab/commit/cec514550be40142c5a00a9c6d650934c4262e61) | [52478124111-1](https://github.com/davidfowl/wirelab/actions/runs/52478124111/attempts/1) | **INCOMPLETE** · missing or expired CSV | **INCOMPLETE** · missing or expired CSV | [JSON](runs/52478124111-1.json) |
| 2026-12-29 03:31 | [`1dbbf6eb`](https://github.com/davidfowl/wirelab/commit/1dbbf6eb916eb2ba34a3e7803844c1289b689a15) | [52441617119-1](https://github.com/davidfowl/wirelab/actions/runs/52441617119/attempts/1) | **PASS** | **PASS** | [JSON](runs/52441617119-1.json) |
| 2026-12-28 03:27 | [`d90d202e`](https://github.com/davidfowl/wirelab/commit/d90d202e51609b3b17d9180e440b580c97b0f641) | [52216933089-1](https://github.com/davidfowl/wirelab/actions/runs/52216933089/attempts/1) | **PASS** | **PASS** | [JSON](runs/52216933089-1.json) |
| 2026-12-27 03:25 | [`47697598`](https://github.com/davidfowl/wirelab/commit/47697598dba412fc79d3271bf1c5633f9fdbee57) | [52050410983-1](https://github.com/davidfowl/wirelab/actions/runs/52050410983/attempts/1) | **PASS** | **PASS** | [JSON](runs/52050410983-1.json) |
| 2026-12-26 06:25 | [`02bb13d4`](https://github.com/davidfowl/wirelab/commit/02bb13d407719d31c5aa0847eb1236f6fa4a8176) | [51909024818-1](https://github.com/davidfowl/wirelab/actions/runs/51909024818/attempts/1) | **PASS** | **PASS** | [JSON](runs/51909024818-1.json) |

<details><summary>Quiet memory for previous attempts in this table</summary>

| Attempt | Server | First (KiB) | Max 2–3 (KiB) | Early growth | Early >10% | Half-to-half |
|---|---|---:|---:|---:|---|---:|
| [52893695943-1](https://github.com/davidfowl/wirelab/actions/runs/52893695943/attempts/1) | C# | 55,692 | 56,688 | +1.79% | No | -1.20% |
| [52893695943-1](https://github.com/davidfowl/wirelab/actions/runs/52893695943/attempts/1) | Blood | 26,760 | 27,244 | +1.81% | No | +1.82% |
| [52670744334-1](https://github.com/davidfowl/wirelab/actions/runs/52670744334/attempts/1) | C# | 88,540 | 88,716 | +0.20% | No | +1.21% |
| [52670744334-1](https://github.com/davidfowl/wirelab/actions/runs/52670744334/attempts/1) | Blood | 26,948 | 27,704 | +2.81% | No | +2.81% |
| [52478179632-1](https://github.com/davidfowl/wirelab/actions/runs/52478179632/attempts/1) | C# | 78,276 | 83,516 | +6.69% | No | +7.93% |
| [52478179632-1](https://github.com/davidfowl/wirelab/actions/runs/52478179632/attempts/1) | Blood | 27,324 | 28,372 | +3.84% | No | +4.30% |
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
