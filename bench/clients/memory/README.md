# What filled the C# client process?

[#299](https://github.com/davidfowl/wirelab/issues/299) starts with the
[earlier 160.3 MiB high water mark](../). A live connection serving one
small GET at a time should need very little application state. We wanted
to know how much survives a full collection while the connection remains
reachable. We also wanted to remove repeat work whether or not it showed
up in RSS.

## Account for the memory before optimizing

We used the same origin and send loops as the client comparison at
`64cd7ae`. A fresh process made 20,000 warmup requests and then 40,000
measured GETs over one connection. The origin returned 13 bytes. The
client checked status and length. Two empty controls ran the same
barriers and instrumentation without setting up HTTP. A separate set of
processes supplied CPU and peak memory results without instrumentation.

**The collector explains most of the old peak on this workload.**
[88a5f36](https://github.com/davidfowl/wirelab/commit/88a5f36742cbc57644a1708ca0a8a146ab24f1ac)
set server GC for repository applications. We compared that configuration
with a disposable build changing just the application GC setting.
We did not run the old revision. The library leaves GC policy to its host.

| Probe, median of three | Allocated B/GET | Gen 0 during 40k | Managed before → after forced GC (KiB) | End RSS (MiB) |
| --- | ---: | ---: | ---: | ---: |
| Empty, server GC | — | 0 | 44 → 35 | 26.7 |
| WireLab, server GC | 2,014 | 31 | 2,153 → 106 | 45.4 |
| HttpClient, server GC | 1,847 | 28 | 2,090 → 116 | 52.0 |
| WireLab, workstation GC | 2,014 | 0 | 118,187 → 123 | 158.7 |
| HttpClient, workstation GC | 1,847 | 0 | 108,565 → 116 | 155.4 |
| Empty, workstation GC | — | 0 | 44 → 35 | 26.5 |

Workstation GC collected nothing across the warmup and measurement in
these WireLab runs. About 115 MiB disappeared from the managed total
after a forced compacting collection. Server GC collected often enough
to limit the backlog to about 2 MiB at the end. The difference between
the barriers estimates reclaimable memory. It includes diagnostic work,
collection timing and anything else the process released between samples.
The post-collection number includes runtime objects and the live client.

**Where the pages were.** At the end of the baseline server GC run,
median resident mappings were 25.7 MiB for runtime and framework files,
5.0 MiB in CoreCLR double-mapped views, 3.8 MiB for other files and
10.9 MiB anonymous. The anonymous group includes stacks and native and
managed heaps. The double-mapped pages include stubs and writable aliases.
They are a proxy for JIT usage. IL bytes compiled measure input, not
machine code. Managed bytes overlap these mappings and must never be
added to RSS.

[Raw barriers](memory.csv) include the process peak so far, smaps RSS,
PSS and private dirty pages. PSS divides shared pages between mappings
and is rounded down per mapping. The barriers capture end state. They
cannot split a historical peak exactly. Linux reported a slightly lower
VmHWM after compaction in five samples. We kept both observations.
Heap size, fragmentation and committed bytes are the runtime's most
recent GC snapshot. Zero before the first collection means there is
no snapshot. The two empty controls each allocated 480 B total between
the warm and done barriers, about 0.012 B per measured GET.

## Remove repeated work

1. The two-argument client `Wire` constructor built the same
   `ServerOptions` for each exchange. Share one private, init-only
   default instead. Client timeouts, ownership, cancellation, buffers,
   response values and caller options remain per operation or connection.
   Servers still supply their own settings.
2. The origin sends `Content-Type` every time. After the existing
   length and ASCII case-insensitive equality checks, reuse a literal
   lowercase name. A different name of the same length still goes to
   the full token check and normalization. No values are cached.
   The common request and response field test covers the mixed-case
   spelling, a lookalike, both framings and two read widths.

| Small GET, server GC | Allocated B/GET | Change | Managed after GC (KiB) |
| --- | ---: | ---: | ---: |
| Baseline | 2,013.8 | — | 106.4 |
| Shared defaults | 1,830.0 | −183.7 | 106.8 |
| Known name | 1,965.7 | −48.0 | 111.8 |
| Both | 1,782.4 | −231.4 | 106.7 |

These are process-wide allocated bytes divided by the checked exchanges,
including asynchronous work. The combined saving is about 11.5%.

## Check the generated code and exchange costs

The [synchronous peer](Exchange.cs) returns the complete 13-byte body
on the read following a GET write. It checks response status, body,
header spelling and value, connection reuse and synchronous completion.
A single thread can therefore count its allocations around 65,536 calls
after 4,096 warmups. CPU uses the external process clock around the
measurement handshake. Six permutations include two copies of the same
baseline. We disabled tiering for this separate in-memory test.

| In-memory calls | B/request before → both | Paired CPU change | Control gap |
| --- | ---: | ---: | ---: |
| Fixed, Content-Type | 1,264 → 1,032 | −7.9% | 6.1% |
| Chunked, Content-Type | 1,344 → 1,112 | −5.4% | 8.1% |
| Fixed, Content-TypX | 1,264 → 1,080 | −22.5% | 18.9% |

The [same fixed reply](local.csv) saves 232 B with the known field
and 184 B with its lookalike. This isolates the 48 B string saving.
The caller reuses its request here and the exchange does not suspend,
so the totals differ from the asynchronous socket benchmark.

[FullOpts output](codegen.csv) came from separate x86-64 launches of
the local client. In `SendCoreAsync.MoveNext` calls to the allocation
helper fell from four to three and the `ServerOptions` constructor
call disappeared. Code size fell from 2,111 to 2,100 B. `FieldName`
grew from 213 to 270 B and added one ASCII comparison site. Both
versions call the generic normalizer on misses. These are static call
sites in this build. The allocation counters measure executed behavior.
No JIT listing is needed for replay.

## Check the socket cost separately

[Six balanced rounds](timing.csv) ran the original benchmark client
without the probe. Each candidate occupied each position once. Each
ordered neighbor pair occurred once. The control is the mean of two
launches of the exact same baseline binary within a round. CPU uses
the existing /proc process tick counter and excludes the warmup.
Peak RSS is VmHWM at completion and includes startup and warmup.

| Client, same small reply | Median CPU µs/GET | Median peak MiB |
| --- | ---: | ---: |
| WireLab control | 111.50 | 45.4 |
| WireLab both changes | 106.88 | 45.2 |
| WireLab control with workstation GC | 108.50 | 158.6 |
| HttpClient | 116.25 | 52.2 |
| Go net/http | 89.88 | 12.0 |

The combined build had lower peak RSS than both controls in
6/6 rounds. A median paired reduction of 0.4% is small. The larger
difference from the old result comes from collector policy. An empty
.NET control already used about 26.7 MiB here. The smallest combined high water mark in the two socket comparisons
was 46,028 KiB. The Go target remains open. The 4.0% paired CPU decrease was smaller than the 26.3% median
gap between identical builds and beat both controls in only 2/6 rounds.
The [repeat](repeat.csv) moved the origin from CPUs 1 and 2 to CPU 2
alone, away from the compiler. It compared just the three WireLab
processes in all six orders. Peak RSS fell 0.5% (5/6 wins). This time
CPU rose 8.9% against a 5.9% control gap. We kept both runs.

To reduce variation across process launches we also loaded the two
baseline copies and one trial into separate assembly load contexts
in a [shared .NET process](Shared.cs). Each kept its own connection.
The driver checks the library context and uses the existing WireLab
send loop and response checks with the small workload fixed at compile
time. This can generate different code from the standalone benchmark.
After 20,000 warmup exchanges per
connection, the parent measures the process CPU around batches of
4,096 exchanges. Each process runs the six orders twice. Three fresh
processes rotate which client loads and warms first. This gives 36
comparisons across 442,368 measured socket exchanges. The collector,
JIT and scheduler can carry work across batch boundaries. The same
process cannot attribute retained pages to one client.

[Paired CPU changes](shared.csv) by process were +7.9%, −5.2% and
−8.8%. The median across all 36 batches of three was −1.3% with a
15.0% control gap. The trial beat both controls in 12/36 comparisons.

**Decision.** Keep the two changes for the repeated allocation savings
and small reduction in process peaks. CPU remains inconclusive across
the three designs. We cannot exclude a small cost. Repeat on a quiet
host and after runtime async changes. The library adds no forced
collections, global GC settings or shared connection state.

## How small can it get?

**Smaller than Go, if the application asks for it.** Medians of five shuffled rounds of 40,000 small GETs on one connection, 27 December 2026:

| Setting | Peak MiB | CPU µs/GET (lowest to highest) |
| --- | ---: | ---: |
| WireLab, Native AOT, 1 MiB gen0 | **9.8** | 75.5 (63 to 81) |
| HttpClient, Native AOT, 1 MiB gen0 | 10.6 | 73.5 (63 to 74) |
| Go net/http | 13.0 | 74.0 (73 to 76) |
| WireLab, workstation GC, 1 MiB gen0 | 45.8 | 71.8 (67 to 86) |
| WireLab, server GC, as in this repository | 47.4 | 75.2 (69 to 84) |
| HttpClient, workstation GC, 1 MiB gen0 | 53.8 | 77.0 (65 to 82) |
| WireLab, Native AOT, default gen0 | 130.4 | 72.8 (64 to 83) |
| WireLab, workstation GC, the .NET default | 174.5 | 69.2 (62 to 76) |

Both parts are needed. Native AOT drops the JIT and most of the runtime files. A small first generation (`DOTNET_GCgen0size=0x100000`) makes the collector run before garbage piles up. On the JIT runtime an empty program already takes about 27 MiB, so there Go stays out of reach. CPU overlaps in all rows.

The library builds with Native AOT without warnings. These are choices for an application, so the library sets neither. A small gen0 suits a program with little live memory. We have not measured it under a load that keeps much more alive.

[Raw rows](settings.csv). Native AOT: `dotnet publish bench/clients/csharp -c Release -r linux-x64 -p:PublishAot=true -p:ServerGarbageCollection=false -p:InvariantGlobalization=true`. Workstation GC: `DOTNET_gcServer=0`. The JIT rows had 60,000 requests of warmup, the others 20,000.

## Reproduce

Linux x86-64, .NET SDK 11.0.101, .NET 11.0.1 and Go 1.27.5, using
the public client and library at 64cd7ae. The repository moved to
4d1cd43 during the run without changing these sources. The host had
a four-CPU quota. A compiler build was active on CPUs 0 and 1.
The loopback client used 3 and 4 and the origin 1 and 2. The results
apply to this host, connection count and runtime. Start in the root
with the repository tools, Go on PATH and exclusive benchmark ports.
Select four available CPUs. Keep the runtime's default socket scheduling.

```sh
source env.sh
(cd bench/clients/origin && go build -o origin main.go)
(cd bench/clients/go && go build -o client main.go)
m=bench.clients.memory
out=$(mktemp -d)
for flavor in probe plain; do
    args=()
    if [ "$flavor" = plain ]; then args+=(--plain); fi
    for v in before defaults fields both; do
        python -B -m "$m.build" "$out/$flavor/$v" --variant "$v" "${args[@]}"
    done
    python -B -m "$m.build" "$out/$flavor/workstation" --workstation "${args[@]}"
done
for mode in memory timing; do
    taskset -c 1-4 python -B -m "$m.run" "$out" "$mode" > "$out/$mode.csv"
done
python -B -m "$m.local" "$out" build
taskset -c 2-4 python -B -m "$m.run" "$out" repeat > "$out/repeat.csv"
taskset -c 4 python -B -m "$m.local" "$out" collect > "$out/local.csv"
taskset -c 4 python -B -m "$m.codegen" "$out" > "$out/codegen.csv"
python -B -m "$m.shared" "$out" build
taskset -c 2-4 python -B -m "$m.shared" "$out" run > "$out/shared.csv"
python -B -m "$m.report" "$out"
```

Use `python -B -m bench.clients.memory.report` to replay the stored
rows and `python -B -m unittest bench.clients.memory.{test_build,test_maps,test_report}`
for the controls. The build changes files in temporary copies only.
