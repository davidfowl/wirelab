[Connection policy](../../../../spec/CONNECTIONS.md#why-can-a-30-ms-pause-end-in-eof) / [#147](https://github.com/davidfowl/wirelab/issues/147)

# Why can a 30 ms pause end in EOF?

**The listener starts its idle clock when it waits for the next request.** The client starts its pause when it has verified the previous reply. The client can still be reading a perfect 200 after the server has given its slot to someone else.

### One connection we can explain

The [driver](control.py) connects to a one-slot private copy of the .NET 11 example. A GET succeeds. We leave the reply unread, connect another client, verify its reply, then finish reading the first one. The first client waits 30 ms before sending again. These times are relative to the first worker's idle mark on Linux.

| Event | Milliseconds |
| --- | ---: |
| Worker starts waiting for the next request | 0 |
| Worker records the candidate after a scan at 107 ticks | 110.514 |
| Worker records sending shutdown | 120.729 |
| First client verifies the previous 200 | 128.979 |
| First client begins its second GET | 159.125 |
| Client observes EOF | 159.293 |

[Client](fixture/pressure/clients.json) · [worker](fixture/pressure/server.log) · [without a waiter](fixture/free) · [deliberately early](fixture/early)

The client paused 30.146 ms. With no waiting peer we left the response unread for at least 200 ms and both GETs completed. Changing only the private build's 100 ms interval to 10 ms produced the same apparent EOF but failed eligibility at 13 ticks. The control waits for specific events. It cannot give the frequency of this ordering in an application.

### What does Lean establish?

The server compares timestamps rounded down to whole milliseconds. A difference of 100 ticks needs at least **99,000,001 ns**. Suppose the candidate was logged by the time the next send began. At most the client's pause fits between verification and that marker. At least the following amount of the selected wait must already have elapsed by verification.

```text
max(0, 99,000,001 ns − client pause)
```

[Lean](../../../../lean/BusyGap.lean) proves this bound is tight for every pause. In the example it gives 68.854 ms. We directly measured 110.514 ms from mark to candidate, all before verification. We stop counting at the candidate even if the client waits longer. The proof also shows that the same client events can fit a 99-tick or a 100-tick selection.

A candidate is logged before the atomic claim. We report a decision before the next send only if the **successful claim log** precedes the send attempt. Otherwise their order can remain unresolved. The [validator](validate.py) checks socket and slot identities, a full listener at a positive poll, a unique waiter dispatch, the final uninterrupted wait, read cancellation, shutdown and release. The timestamps are samples around operations. Lean assumes the integer clocks, trace correspondence and shared Linux monotonic time base. It cannot infer packet arrival or why a worker was late.

### Did the full listener make progress?

We ran the [same 128 clients and 40 follow-ups](../../../../spec/CONNECTIONS.md#does-the-server-keep-working-when-all-128-clients-pause) with the requested 30 ms sleeps and another client after 200 ms. Each placement ran all four combinations of message segmentation and instrumentation, then repeated them in reverse order. We ran the whole experiment twice. Every cell below covers four launches, each expecting 5,248 incumbent replies. The additional client always received a complete reply. All 16 instrumented runs saw 128 occupied slots when the listener observed a queued connection.

| CPUs | Writes | Server | Replies | EOFs | Never attempted | Waiter range, ms |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Separate | Complete GETs | Ordinary | 20,918 | 3 | 71 | 255–1,323 |
| Separate | Complete GETs | Logged | 20,913 | 3 | 76 | 297–1,170 |
| Separate | One byte ahead | Ordinary | 20,992 | 0 | 0 | 1,055–1,415 |
| Separate | One byte ahead | Logged | 20,992 | 0 | 0 | 1,094–1,976 |
| Shared | Complete GETs | Ordinary | 20,992 | 0 | 0 | 1,130–1,774 |
| Shared | Complete GETs | Logged | 20,992 | 0 | 0 | 1,096–1,640 |
| Shared | One byte ahead | Ordinary | 20,992 | 0 | 0 | 1,222–1,609 |
| Shared | One byte ahead | Logged | 20,992 | 0 | 0 | 1,024–1,819 |

The ordinary application had [process counters](../metrics/monitor.py) and no worker events. Its three misses followed observed pauses of 87.90, 242.56 and 30.10 ms. On that last miss 137.71 ms elapsed between send attempts. The previous reply accounted for 107.61 ms of that interval. **All three causes remain unknown.** The historical 83.68 ms case in [#147](https://github.com/davidfowl/wirelab/issues/147) also lacks worker events.

| Logged failure | Idle ticks at scan | Mark to client verification, ms | Verification to next attempt, ms | Retirement marker preceded attempt by |
| --- | ---: | ---: | ---: | ---: |
| Client 51, follow-up 13 | 113 | 10.848 | 102.790 | 69 µs |
| Client 13, follow-up 15 | 127 | 13.879 | 353.855 | 12,619 µs |
| Client 61, follow-up 16 | 100 | 0.132 | 107.798 | 898 µs |

All three follow-ups began after the retirement decision. No worker logged a positive read of that next GET. On the first, the waiter spent 234.478 ms from first positive poll to accept, then 0.583 ms to a verified reply. An active connection can keep its slot. The separate **idle** admission check retains the 1,000 ms limit. A public run outside this comparison admitted waiters in 31 and 6 ms before failing on busy client 56, follow-up 15 after a 110.64 ms pause.

### How much work did this take?

Medians per ordinary process across four runs. CPU includes the runtime and observer. Peak RSS includes startup. Client p99 measures time beyond the requested sleep. The queue column measures the longest delay of a sampled managed callback in each run. It cannot time the worker that handled a particular request.

| CPUs | Writes | Server CPU, ms | Allocated bytes | Peak MiB | Client overshoot p99, ms | Longest callback delay, ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Separate | Complete | 852 | 6,309,136 | 41.69 | 74.16 | 159.76 |
| Separate | Split | 725 | 7,396,240 | 42.63 | 107.12 | 76.34 |
| Shared | Complete | 654 | 6,307,424 | 41.61 | 172.41 | 180.76 |
| Shared | Split | 690 | 7,391,476 | 42.57 | 130.24 | 325.07 |

[First run](results/placements.jsonl) · [builds](results/first-builds.json) · [repeat](results/repeat.jsonl) · [builds](results/repeat-builds.json)

The unmodified application and library matched across runs. The temporary probe and startup hook were rebuilt and have different hashes. Linux x86-64, SDK 11.0.101. CPU 2 for the client, 4 or 2 for the server. Other jobs shared the four-CPU quota. The throttle counter increased by 188 and 5 across the two experiments including builds. The samples differ in completed work. Changing placement also changes when clients and workers can run. These results cannot isolate the effect of affinity or establish a deployment budget.

### Replay

From the repository root, run the small control, the recorded interval checks and the synthetic mutations without a listener.

```sh
source env.sh
python -m tests.server.admission.busy_gap.report
python -m unittest tests.server.admission.busy_gap.test_report tests.server.admission.busy_gap.test_validate \
  tests.library.test_busy_progress tests.library.test_busy_timeline
```

The published JSON lines preserve the results of all launches, every failure and selected worker records. They support replay of the arithmetic. Full history checks require fresh captures. Use new directories on Linux and substitute two CPUs from your affinity mask.

```sh
dotnet build examples/csharp -c Release
python -m tests.server.admission.busy_gap.control --keep ../scratch/control
python -m tests.server.admission.busy_gap.control --replay ../scratch/control
python -m tests.server.admission.busy_gap.run --keep ../scratch/placement --cpus 2 4
python -m tests.server.admission.busy_gap.run --replay ../scratch/placement > placement.jsonl
python -m tests.library.idle_slots csharp
```

The full driver and its replay exit nonzero on any miss or inconclusive pressure check. Both measurements here failed. The earlier checks and [#4](https://github.com/davidfowl/wirelab/issues/4) stay open.
