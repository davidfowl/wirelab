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
