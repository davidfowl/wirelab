# WireLab · HTTP/1.1 server health

[Latest soak](https://github.com/davidfowl/wirelab/actions/runs/51909024818/attempts/1) · 2026-12-26T06:25:59Z · workflow_dispatch · [`02bb13d4`](https://github.com/davidfowl/wirelab/commit/02bb13d407719d31c5aa0847eb1236f6fa4a8176) · attempt 1 · workflow **success**

[Dashboard](https://github.com/davidfowl/wirelab/tree/soak-history) · [Soak history](https://github.com/davidfowl/wirelab/blob/soak-history/history.csv) · [Soak runs](https://github.com/davidfowl/wirelab/actions/workflows/nightly-soak.yml) · [Recording status](https://github.com/davidfowl/wirelab/actions/workflows/soak-dashboard.yml) · [Limits and method](https://github.com/davidfowl/wirelab/tree/main/bench/soak)

## Latest recovery check

| Server | Soak | Periods | Errors | Worst p99 | Slowest GET | Peak / limit | Quiet RSS growth |
|---|---|---:|---:|---:|---:|---:|---:|
| [C#](https://github.com/davidfowl/wirelab/actions/runs/51909024818/job/160489771663) | **PASS** | 20/20 | 0 | 8.60 ms | 54.96 ms | 158.5 / 176.0 MiB | +0.51% |
| [Blood](https://github.com/davidfowl/wirelab/actions/runs/51909024818/job/160489771459) | **PASS** | 20/20 | 0 | 3.97 ms | 24.18 ms | 58.2 / 73.5 MiB | +5.77% |
| Native Rattle | No adapter | — | — | — | — | — | — |

Each job runs 20 × 30 s on loopback. A pass requires all checks including shutdown. Wrong replies, any unrecovered request credit, a small GET over 2 s or quiet RSS growth above 10% fail the check. Missing evidence cannot pass.

## Fast checks

[Latest attempt](https://github.com/davidfowl/wirelab/actions/runs/51928514086/attempts/1) · 2026-12-26T09:30:47Z · [`eb8d8eb9`](https://github.com/davidfowl/wirelab/commit/eb8d8eb9a162c186cc782726f2543e00e7601fc9) · workflow **success** · job 105 s

| Check | Latest attempt | Step time | Last pass or failure · run start | Tested revision |
|---|---|---:|---|---|
| C# · .NET 11 | **SUCCESS** | 13 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/51928514086/attempts/1) · 2026-12-26 09:30 UTC | [`eb8d8eb9`](https://github.com/davidfowl/wirelab/commit/eb8d8eb9a162c186cc782726f2543e00e7601fc9) |
| Blood · native | **SUCCESS** | 48 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/51928514086/attempts/1) · 2026-12-26 09:30 UTC | [`eb8d8eb9`](https://github.com/davidfowl/wirelab/commit/eb8d8eb9a162c186cc782726f2543e00e7601fc9) |
| Rattle · rustc compatibility | **SUCCESS** | 11 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/51928514086/attempts/1) · 2026-12-26 09:30 UTC | [`eb8d8eb9`](https://github.com/davidfowl/wirelab/commit/eb8d8eb9a162c186cc782726f2543e00e7601fc9) |
| Lean · body credit | **SUCCESS** | 5 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/51928514086/attempts/1) · 2026-12-26 09:30 UTC | [`eb8d8eb9`](https://github.com/davidfowl/wirelab/commit/eb8d8eb9a162c186cc782726f2543e00e7601fc9) |
| TLC · admission | **SUCCESS** | 9 s | [SUCCESS](https://github.com/davidfowl/wirelab/actions/runs/51928514086/attempts/1) · 2026-12-26 09:30 UTC | [`eb8d8eb9`](https://github.com/davidfowl/wirelab/commit/eb8d8eb9a162c186cc782726f2543e00e7601fc9) |

[All fast results](https://github.com/davidfowl/wirelab/blob/soak-history/checks.csv) · [Workflow runs](https://github.com/davidfowl/wirelab/actions/workflows/fast-checks.yml) · [Scope](https://github.com/davidfowl/wirelab/blob/main/docs/guide.md#fast-checks-on-main)

Skipped and missing checks provide no new evidence. The Rattle check uses rustc only. Lean and TLC check shared models. None of these checks grants release approval.

## Production readiness

**All seven criteria remain open for each server.** The table lists the evidence
still needed for one build and deployment. It is a maintained snapshot of the
[release checklist](https://github.com/davidfowl/wirelab/blob/main/docs/READINESS.md#production-exit-criteria).
Follow the linked trackers for individual checks. CI updates fast check results and soak trends automatically.

| Criterion | C# · .NET 11 | Blood | Native Rattle |
|---|---|---|---|
| [HTTP/1.1 behavior](https://github.com/davidfowl/wirelab/issues/6) | Candidate profiles and cancellation | Candidate profiles and ownership | Candidate profiles and [duplex progress](https://github.com/davidfowl/wirelab/issues/175) |
| [Security and proofs](https://github.com/davidfowl/wirelab/issues/7) | Owner review on shipped build | Owner review on shipped build | Owner review on shipped build |
| [Interoperability](https://github.com/davidfowl/wirelab/issues/8) | Deployed proxy matrix | Deployed proxy matrix | [Proxy coverage](https://github.com/davidfowl/wirelab/issues/79) |
| [Resources](https://github.com/davidfowl/wirelab/issues/2) and [progress](https://github.com/davidfowl/wirelab/issues/4) | Busy clients and process limits | Scoped worker contention | Blocking worker contention |
| [Sustained performance](https://github.com/davidfowl/wirelab/issues/9) | Dedicated hosts and budgets | Dedicated hosts and budgets | Soak adapter, hosts and budgets |
| [Operations](https://github.com/davidfowl/wirelab/issues/10) | Drain and rollback under load | Drain and rollback under load | Drain and rollback under load |
| [Reproducibility](https://github.com/davidfowl/wirelab/issues/11) | Clean build and independent review | Clean build and independent review | [Clean compiler build](https://github.com/davidfowl/wirelab/issues/14) and review |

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
