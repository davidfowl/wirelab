# Sending a short response on .NET 11

[The reader measurements](../README.md) identified 1,726 allocated bytes per request between handler return and the final write. We staged the head in a connection-owned pooled buffer, formatted numbers and Date into UTF-8 and included a fixed-length body when it fit in the remaining space.

Six alternating pairs of [stream trials](inline.csv) used the same probe and handlers on both builds. Each workload ran 8,192 requests per trial after 2,048 warmup requests. These are medians from the synchronous, warmed probe.

| Workload | Before, total bytes allocated per request | After | Writes per response before → after |
| --- | ---: | ---: | ---: |
| Short GET | 2,907 | 1,053 | 2 → 1 |
| One 4 KiB field | 19,419 | 17,565 | 2 → 1 |
| Fifty small fields | 12,923 | 11,069 | 2 → 1 |
| One byte per read | 3,403 | 1,029 | 2 → 1 |

The measured send interval dropped to zero managed bytes on all four workloads. Each returns the same three-byte body and three application fields. This excludes cold pool misses, suspended I/O, trailer declarations and handler allocation. The short GET still allocates 808 bytes during receive and 240 in the handler, plus connection costs.

**The [socket trials](socket.csv) do not show a speedup.** Median server CPU rose from 217 to 246 µs/request and median peak RSS fell from 53.11 to 52.78 MiB. CPU ranged from 156–240 µs before and 143–501 µs after. These short, single-connection runs shared the machine with proof checks. The measurements cannot establish sustained CPU, tail latency or memory under concurrency.

## Reproduce

Use the [reader experiment instructions](../README.md#reproduce) with baseline `d515fd4` and the probe from the commit introducing this page. Both builds use the same 128-slot listener. Run the default inline and socket trials. The [probe](../Program.cs) validates every response and records write counts. The [report](../../report.py) verifies matching request counts and wire sizes.
