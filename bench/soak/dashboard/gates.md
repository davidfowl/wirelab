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
