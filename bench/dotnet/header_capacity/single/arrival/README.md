[Singleton field capacity](..) / [#201](https://github.com/davidfowl/wirelab/issues/201)

# How long did a slow GET take after its reply arrived?

For each four-client process we kept the 41 slowest GETs out of 4,096.
The median share of their combined time **after Linux timestamped the
last data read** was 38.40% on stock and 51.69% with the capacity hint.
Even identical stock builds gave 42.74% and 50.88%. These observations
cannot attribute the earlier p99 increase to a change in the server.

| Eight pairs | CPU | Wall | Both higher | p99 | p99 higher | Managed bytes saved per GET |
|---|---:|---:|---:|---:|---:|---:|
| Same library twice | +3.75% | +19.18% | 5/8 | +22.36% | 5/8 | −0.55 |
| Stock then hint or reverse | +11.74% | +14.61% | 4/8 | +20.10% | 5/8 | 47.42 |

The [original screen](../sockets.py) requires a median paired increase
above 5% and at least seven rises in eight pairs for p99, or the same
conditions jointly for CPU and wall. Neither fired here. The [first
p99 flag](..) still stands. The candidate saved allocations in all eight
pairs and stays experimental. In the stock/hint pairs, median throughput
was 8,868 and 7,723 GET/s respectively. Median peak memory was 54.14 and
54.53 MiB. These are shared-host observations.

## What did we time?

The [receiver](receive.py) retains the software timestamp from the last
nonempty recvmsg of each response. EOF cannot replace it. The original
[wire checks](../../../../library.py) still check fields, payload, Date,
connection disposition and final EOF. No request is pipelined.

| Field | Interval |
|---|---|
| pre | Previous sample end through preparation, including connect on the first request |
| wire | Immediately before sendall to receive timestamp, including sender scheduling, both TCP stacks and server work |
| late | Timestamp to user-space receive return, including buffering, scheduling and syscall overhead |
| post | Remaining time through validation and final EOF where applicable, including clock sampling |

Elapsed time uses a monotonic clock. Two bracketed realtime samples place
the kernel timestamp inside it. Missing, truncated, backwards or inconsistent
timestamps fail the capture. TCP coalescing and splitting affect which data
a timestamp describes. These clocks cannot isolate server CPU or scheduler
delay. The [control](results/control.json) waits 10 ms after readability and
another 10 ms after reading. Both delays appeared in their intended phases.

The [process records](results/4.jsonl) include rank summaries and 41 rows
per process in descending order, each containing a lane-major index followed
by total, pre, wire, late and post nanoseconds. The last retained row is
nearest-rank p99. We sum phases over those same requests before computing
each share. The other 4,055 observations per process are summarized only.
The [ordinary reader](results/ordinary.jsonl) ran on the same stock binary
before or after each identical pair. The timestamped stock baseline had
+22.44% median paired wall time and −0.51% p99 against it. Instrumentation
changes the experiment.

## Replay or capture

From the repository root, replay the checked-in results with Python.

```sh
module=bench.dotnet.header_capacity.single.arrival
results=bench/dotnet/header_capacity/single/arrival/results
python -B -m "$module.report" "$results"
python -B -m "$module.observer" "$results"
python -B -m unittest "$module.test_receive" "$module.test_report"
```

For a new folder on Linux x86-64 use the pinned .NET 11 SDK and four
available logical CPUs. The first two serve the clients. The other two
serve the server and coordinator. This run shared a four-CPU quota.

```sh
source env.sh
DOTNET_PROCESSOR_COUNT=2 python -B -m "$module.capture" ../scratch/arrival --cpus 0 2 3 4
```

The [capture](capture.py) reuses the [previous order](../repeat.py),
32 warmup and 64 timed connections of 64 GETs each, server GC and disabled
tiering. Each pair swaps only [one library](results/sockets.json).
Detailed sample transfer happens after the server counters stop.
