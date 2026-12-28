# Does the deadline depend on a new process?

Keep the [eight-slot split check](eight_split.md), including the
strict one-second deadline and every reply, announcement, EOF and
reconnect check. Run it twice on the same listener with different
clients. Expect less CPU in the second .NET wave if startup work
mattered in the first. A second-wave miss before the first final
suffix would show this problem can persist past the first workload.

Use one process per pinned host per order, CPUs 0 and 1 and the
traced client throughout. Reverse on independent builds. At each
boundary, wait at least 300 ms after the previous clients finish
and check the listening port in Linux TCP tables. Require exactly
one listener and no connections except TIME_WAIT. This snapshot
cannot show whether internal slot cleanup finished. Separate
server and client CPU during each workload. Exclude the gap and
sample current RSS in addition to the process peak, which carries
over across waves. Keep failures and retain the original cases.

## A repeat still runs out of time

All 5,264 replies checked. Five of eight first waves met the
deadline. Only three of eight second waves did. In two of the
second waves, no client attempted its final suffix in time.
All 24 port snapshots contained only the expected listener and
zero or more TIME_WAIT entries.

The .NET 11 server used **more** CPU in the second wave of each
order even though the waiter got faster. Neither second wave met
the deadline. The reverse one missed by 41,271 ns. This contradicts
the prediction that a second check would already be cheaper. There
are no runtime compilation events here to explain why. Two waves
cannot establish a steady state or a memory trend.

[First](second-split.jsonl.gz) and [independent reverse](second-split-reverse.jsonl.gz)
on the same pins as [before](eight_split.md). Each pair is first /
second in ms. RSS is KiB at the three boundaries. First attempt
means the earliest owner's final send relative to waiter start.

| Order | Server | First attempt | Verified waiter | Server CPU | Client CPU | RSS |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| First | Blood | 994.648 / 998.602 | 995.935 / 1000.170 | 31.502 / 27.369 | 61.218 / 58.348 | 2512 / 2684 / 2704 |
| First | Rattle | 994.737 / 994.098 | 995.756 / 997.469 | 24.322 / 17.526 | 94.253 / 63.655 | 1148 / 1512 / 1512 |
| First | C# | 1007.944 / 1000.251 | 1012.499 / 1001.239 | 213.097 / 360.774 | 67.072 / 57.953 | 34348 / 39300 / 45224 |
| First | Armed Blood | 993.793 / 999.762 | 994.733 / 1001.023 | 28.297 / 48.602 | 59.595 / 69.741 | 2524 / 2732 / 2744 |
| Reverse | Armed Blood | 992.198 / 997.404 | 993.059 / 999.022 | 27.011 / 26.283 | 58.740 / 53.974 | 2504 / 2668 / 2692 |
| Reverse | C# | 1013.083 / 998.769 | 1019.965 / 1000.041 | 248.878 / 371.454 | 70.915 / 71.285 | 34644 / 39600 / 45496 |
| Reverse | Rattle | 998.788 / 997.855 | 999.729 / 999.010 | 25.380 / 22.040 | 82.884 / 71.888 | 1144 / 1512 / 1512 |
| Reverse | Blood | 1005.338 / 1018.772 | 1007.810 / 1020.299 | 40.153 / 31.621 | 58.298 / 65.214 | 2508 / 2656 / 2680 |

Reverse Blood shows why CPU alone cannot qualify the change. Its
server used 8.5 ms less CPU on the repeat. On the earliest final
sender's path through the preceding 39 exchanges, extra sleep fell
from 16.310 to 8.438 ms but time from send completion through
reply verification rose from 15.588 to 34.937 ms. That interval
includes client scheduling. No handover at the last suffix could
bring this waiter under one second. In contrast, first-order armed
Blood still had 0.238 ms available and took 1.261 ms to verify the
waiter. A trace cannot assign this whole interval to the server.

The sampled peak in each record is VmHWM at workload end. RSS
after the gap can exceed that earlier sample. The paired waves
share process state, have a fixed order and use tracing. Keep
the original ordinary results and every timing failure. This
does not qualify any server or compare throughput.

## Reproduce

Use the [same builds, timing lock and environment](eight_split.md#replay-and-limits).
Use a new path and independent builds with `--reverse` for the
other order. Both captures and replays exit 1 on the recorded
deadline misses.

```bash
m=bench.blood.current_refill.global_watch
taskset -c 0,1 python -B -m "$m.second_split" "$out/pair.jsonl.gz" --capture "$out/apps" "$out/src/rattle/bazel-bin/hello"
python -B -m "$m.second_split" "$out/pair.jsonl.gz"
python -B -m unittest "$m.test_second_split" "$m.test_eight_split" "$m.test_cutoff" "$m.test_eighth" "$m.test_eighth_model" "$m.test_lone_head"
```

blood_hot independently ran reverse. Replay checks the original
deadline, [Lean partition](../Dispatch.lean) and [cutoff](Cutoff.lean).
The existing [TLC model](Cutoff.tla) applies within a wave. It
does not model the gap or server state. Tests project all 16
waves to the [Vigil decisions](../../../../spec/vigil/refill_edge.vigil).
A copied first result can pass a single-wave replay. The new
boundary checks reject it, a missing wave, a gap one ns too
short and a socket still connected. Recorded snapshots and
timestamps cannot authenticate which process ran.
