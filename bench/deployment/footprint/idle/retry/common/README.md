# Can both transports share the same idle wait?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Source change](edit.py) · [Reproduce](../commands.md#share-one-empty-read-between-transports)

After a reply on a persistent connection, both socket types wait for
readiness before renting an input buffer. Only the Linux watch can
try a receive and immediately retry the empty wait on `WouldBlock`.
The [first retry](../) and [reload](../reload/) duplicated the wait
to keep that loop separate. Here the two paths branch after one await.

## What did the shared wait change?

| Question | Evidence | Result |
| --- | --- | --- |
| How large is the suspended read? | [Heap census](heap.md) | 120 B, the same as reload. Stock used 104 B. |
| Did a quiet socket retain a destination? | [Ten launches](quiet/) | 0 of 30,000 pending receives. The control retained all 6,000. |
| What if a report arrives with no bytes? | [Controlled waits](../../../../../../spec/vigil/traces/idle_retry_common.trace) | Across reuse, EOF and graceful stop the shared wait held zero bytes. Stock held 8 KiB each time. |
| Does a GET arriving during retry need another notification? | [Vigil replay](../model.md#can-a-successful-response-hide-a-missed-wakeup) | 0 of 8 runs. All 8 altered readers needed help, even though every GET eventually returned 200. |

The [compiled check](../verification.md#what-changes-when-both-transports-share-a-wait)
follows the selected token through the retry and checks the portable
socket's ordinary read. Both managed builds passed the 20 consumer
groups and progress checks. The four-slot control timed out as intended.
Each native host passed 535 EOF cases and 45 field and reuse GETs.

The census, quiet trial and instrumented race use separate .NET 11
JIT builds. The controlled waits use the managed inputs to the Native
AOT comparison. The [report](../report.py) checks those two identities
against the timing manifest. None of these observations establishes
a bound on the application's total memory or on simultaneous
cancellation and data arrival.

## Should this replace the shipping reader?

**Keep the current reader.** Both paired CPU targets passed. The memory
target requires lower proportional set size (PSS) than both controls in
all six rounds. The shared wait managed three rounds with peers open
and four after drain. None of the three designs has met both targets.

The [22 Native AOT launches](trials.jsonl) used the [same workload](../#does-the-retry-have-a-cost).
Each ordinary round ran stock, the shared wait and a second copy of
the stock executable in a different order. All 2,156,000 GETs passed
including warmup, final reuse and four diagnostic launches. All 2,112
wave decisions agreed with Lean. There were no throttled periods.

| Median of six ordinary launches | Stock | Shared wait | Identical stock repeat |
| --- | ---: | ---: | ---: |
| End PSS, MiB | 16.42 | 15.14 | 15.20 |
| Empty PSS, MiB | 16.47 | 15.37 | 15.54 |
| Server CPU, µs/paced GET | 12.67 | 11.68 | 12.75 |
| Server CPU including setup, µs/GET | 14.25 | 13.15 | 13.91 |
| Driver CPU, µs/paced GET | 17.76 | 16.56 | 18.49 |
| GET/s at this pace | 20,133.5 | 20,138 | 20,147.5 |
| Dispatch p99, ms | 19.41 | 16.79 | 45.29 |
| Exchange p99, ms | 30.27 | 20.00 | 24.24 |
| Scheduled p99, ms | 54.88 | 47.57 | 95.57 |
| Total late waves | 18/576 | 12/576 | 26/576 |

Within each round we measure the change from the mean of the two
controls. Median paced CPU fell 12.34% and CPU including setup fell
11.89%. The candidate used more CPU than both controls in two rounds.
Identical builds differed by up to 45.18% on paced CPU. The driver
also ran late less often on the shared wait. These data cannot
establish a speedup or isolate the server's effect on scheduled latency.

End PSS fell 2.10% paired and empty PSS fell 2.27%. Control spread
reached 16.54% and 15.77% respectively. Two separate probes measured
409.27 and 409.61 B allocated per paced GET for the shared wait versus
410.58 and 411.04 for stock. After collection with open peers the heaps
were 3.059 and 3.039 MiB versus 3.062 and 3.030. Allocation per request,
live frame size and resident process memory answer different questions.

The next comparison should separate the memory kept by the .NET
runtime from that kept by the request path on the same build. A
16-byte frame difference across 1,000 clients amounts to about 0.015
MiB. The variation between identical builds is much larger.
