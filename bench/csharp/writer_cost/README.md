[Performance experiments](../../README.md) / [Response writers](../../WRITERS.md)

# Where did the .NET 11 CPU time go?

The [first experiment](../../WRITERS.md#native-servers-on-loopback) saw higher CPU in all four pairs after adding the writer. **The increase did not repeat consistently.** On a fresh comparison with the same SDK and eight balanced trials, the revised executable used more CPU in three pairs. We also found a larger and more repeatable effect by changing how the runtime dispatches socket completions.

## Separate the handler from the library

We rebuilt [5f8e1da](https://github.com/davidfowl/wirelab/commit/5f8e1da) and [e479c1f](https://github.com/davidfowl/wirelab/commit/e479c1f) with SDK 11.0.101, runtime 11.0.1, Release. Each block rotates four processes through every position. Each build follows every other build once in a block. The bridge runs the original application binary with just the new library substituted. The repeat launches the exact same files as the revised process.

| Build | Application | Library | Median CPU, 3 B (µs/req) | Median CPU, 64 KiB (µs/req) |
| --- | --- | --- | ---: | ---: |
| Before | Array | Original | 330.4 | 275.1 |
| Bridge | Array | Revised | 267.5 | 408.1 |
| After | Writer | Revised | 355.2 | 313.2 |
| Repeat | Writer | Revised | 382.4 | 499.3 |

[Default socket trials](default.csv) use the writer or array only for the tiny response. The 64 KiB route returns the same stored memory on both builds. Each process warms up with 1,024 requests and measures 2,048. Each connection carries 64 sequential requests. [The client](../../library.py) checks the response fields, exact bytes, Date, persistence and closure.

Compute differences **within each trial**. On the short route, the median change from before to after was −61.3 µs/request. Subtracting the column medians gives +24.8 µs/request. Those two statistics can have opposite signs when slow runs land in different pairs. Even the two identical executables differed by a median absolute 80.8 µs/request. With [inline socket completions](inline.csv), after was higher in four of eight pairs. We cannot attribute the original increase to the writer or rule out a small regression.

## Remove socket scheduling

The [stream probe](probe.csv) replays the same route using each revision's response construction and a common validated transport. Each of 32 processes measures 65,536 responses after 2,048 warmups. Tiered compilation is off. All operations complete on the measuring thread. Each response required one write.

| Build | Median CPU (µs/req) | Managed B/req | Handler B/req | Send B/req |
| --- | ---: | ---: | ---: | ---: |
| Before | 3.064 | 990.75 | 240 | 0 |
| Bridge | 3.086 | 1,014.75 | 264 | 0 |
| After | 2.459 | 982.75 | 232 | 0 |
| Repeat | 2.340 | 982.75 | 232 | 0 |

The library change costs 24 managed bytes per request with the original handler. Dropping the three-byte array saves 32 bytes, leaving a net saving of eight. The median paired CPU change was −0.194 µs/request. The identical-binary median absolute difference was 0.406 µs/request. These costs include the inline transport's validation. They cannot be subtracted from socket measurements.

## Change one runtime setting on the current build

We alternated the same [060183a](https://github.com/davidfowl/wirelab/commit/060183a) store binary with default dispatch and with `DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS=1` on the server alone. In [all 16 pairs](current.csv) inline used less CPU. The counters below are medians of eight processes per cell on shared Linux with a four-CPU quota. Peak RSS includes runtime memory. CPU includes user and kernel time on all server threads. Voluntary switch counts sum live threads in Linux /proc on either side of measurement and may miss retired threads.

| Body | Dispatch | CPU µs/req | Voluntary switches/req | Peak MiB | p99 µs |
| --- | --- | ---: | ---: | ---: | ---: |
| 3 B | Default | 394.0 | 2.56 | 38.98 | 2,334 |
| 3 B | Inline | 109.7 | 1.01 | 37.88 | 1,050 |
| 64 KiB | Default | 365.0 | 2.62 | 38.77 | 2,759 |
| 64 KiB | Inline | 103.5 | 1.00 | 37.74 | 1,253 |

The [runtime switch](https://learn.microsoft.com/dotnet/core/runtime-config/networking#inline-socket-completions) allows application continuations on the socket event thread. A blocking or CPU-heavy handler can delay unrelated connections. The 135 .NET library schedules and ten direct client schedules passed with this setting in the adapter processes. The suite exercises functional behavior. It cannot establish fairness or sustained latency under saturation. We left the library defaults unchanged. Follow-up runs check [a paused reader](../../PRESSURE.md) and [blocked handlers and producers](../DISPATCH.md). The latter exposed stalls with inline completions.

## Reproduce on Linux

Start at the repository root with both historical commits available. Use a new directory for the builds. Keep compiler work separate from measurement. The paired command accepts a path to a single store assembly. For the recorded current run the server sources are at 060183a.

```sh
source env.sh
out=$(mktemp -d)
bash bench/csharp/writer_cost/build.sh "$out/builds"
dotnet build comparison/boundary/csharp -c Release
python -m bench.csharp.writer_cost.run "$out/builds" > "$out/default.csv"
python -m bench.csharp.writer_cost.run "$out/builds" --mode inline > "$out/inline.csv"
python -m bench.csharp.writer_cost.probe "$out/builds" > "$out/probe.csv"
python -m bench.csharp.writer_cost.run comparison/boundary/csharp/bin/Release/net11.0/Store.dll --mode paired > "$out/current.csv"
python -m bench.csharp.writer_cost.report "$out"
```

Run `python -m bench.csharp.writer_cost.report` without arguments to verify the committed files. The report checks order, completeness, request counts, allocation sums and timing arithmetic. The two historical socket configurations ran in separate blocks. Compare dispatch settings using the interleaved current trials.
