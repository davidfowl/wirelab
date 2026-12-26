[Server benchmarks](../README.md) / .NET 11 request reader

# What did we save by parsing request heads as bytes?

The [new reader](https://github.com/davidfowl/wirelab/blob/81ef173/src/csharp/Server.cs) searches the connection buffer for the two spaces, decodes just the values the application keeps and pools three internal read operations when they suspend. The [previous reader](https://github.com/davidfowl/wirelab/blob/0c8c107/src/csharp/Server.cs) decoded complete lines and split the request line into an array. Both return owned method, target and field strings. [The split and lifetime checks](../../../spec/START-LINES.md#how-could-the-wire-tests-miss-a-changed-splitter) test different parts of that contract.

**The new library allocated less in all 24 loopback pairs.** On the small response, median allocation fell by 41–42% and CPU fell in 10 of 12 pairs. On the 64 KiB response CPU fell in only 5 of 12 pairs. Median p99 round-trip time rose at both concurrency levels for the larger body.

## What changed with only the HTTP library swapped?

[Raw library comparison](repeat.csv) · Six alternating pairs per row. Every fresh process handled 2,048 warmup and 8,192 measured GETs. Values show the median before and after. CPU change is the median of the six within-pair differences. Each lane has at most one outstanding request.

| Lanes | Body | Managed B/GET | CPU change in µs/GET | Peak MiB | GET/s | p99 µs |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 3 B | 1,179 → 686 | −13.37 | 51.83 → 51.43 | 8,800 → 10,912 | 625 → 455 |
| 4 | 3 B | 1,162 → 688 | −8.84 | 51.95 → 51.62 | 14,896 → 17,552 | 1,342 → 1,074 |
| 1 | 64 KiB | 1,089 → 590 | +19.42 | 51.96 → 51.68 | 9,469 → 7,067 | 419 → 715 |
| 4 | 64 KiB | 1,077 → 591 | +1.01 | 52.04 → 51.77 | 13,621 → 12,239 | 1,131 → 1,710 |

**How stable was that result?** In the [first library run](revisions.csv), allocation fell in all 16 pairs but CPU rose in 11. The [first Kestrel comparison](kestrel.csv) used the same shorter batches. Verification jobs shared the host and the initial revision probes were built separately from the same source. Their binaries differed. For the six-pair runs we waited for the proof and conformance jobs to finish and copied a single benchmark host. Timing still varied. For example, the new one-lane 64 KiB server used 83–224 µs of CPU per GET across six trials. Treat this as a reason to investigate large transfers on a dedicated host.

## Did we close the gap with Kestrel?

[Raw Kestrel comparison](matched.csv) · This is a separate run with the same six-pair design. Our process used less CPU in all 24 pairs. Kestrel still allocated about a third as many managed bytes per small reply. For the large replies our server allocated less every time. Compare servers within this run. The same C# library gave different times in the revision experiment above.

| Lanes | Body | Server | CPU µs/GET | Managed B/GET | Peak MiB | GET/s | p50 µs | p99 µs |
| ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 3 B | C# | 92.82 | 686 | 51.49 | 9,996 | 75 | 461 |
| 1 | 3 B | Kestrel | 122.00 | 221 | 56.49 | 7,689 | 92 | 689 |
| 4 | 3 B | C# | 47.62 | 687 | 51.62 | 18,620 | 162 | 760 |
| 4 | 3 B | Kestrel | 66.53 | 221 | 56.43 | 14,970 | 202 | 1,157 |
| 1 | 64 KiB | C# | 106.08 | 591 | 51.66 | 8,312 | 96 | 556 |
| 1 | 64 KiB | Kestrel | 149.00 | 1,261 | 57.60 | 5,930 | 132 | 745 |
| 4 | 64 KiB | C# | 63.66 | 591 | 51.79 | 14,626 | 223 | 916 |
| 4 | 64 KiB | Kestrel | 100.83 | 1,287 | 57.85 | 10,312 | 307 | 2,115 |

## Which part of the request allocated less?

The [inline probe](../../csharp/Program.cs) supplies validated GETs without suspended reads or writes. It counts allocation between entering the first read and entering the application handler. [Six alternating pairs](inline.csv) used 16,384 measured requests per workload per process. CPU covers the entire exchange, including the probe. Values are medians.

| Input | Receive B/GET before → after | Whole exchange CPU µs/GET before → after |
| --- | ---: | ---: |
| Short GET | 688 → 408 | 3.18 → 2.34 |
| One extra 4,096-byte field value | 17,168 → 8,656 | 8.24 → 5.15 |
| 50 extra fields | 9,104 → 6,024 | 14.19 → 12.83 |
| Short GET, one byte per read | 664 → 408 | 4.55 → 3.32 |

The inline handler allocated 256 B/GET on both builds, the send interval allocated zero and the remaining work averaged 8.75 B/GET. This handler creates the response body for every GET. The socket handler shares a precomputed array. The difference between the two experiments cannot tell us how many bytes were saved by pooling suspended reads. The [suspension experiment](#what-does-pooling-save-when-reads-suspend) changes only pooling and counts actual suspensions.

## Reproduce the comparison

Run at the revision containing these results on Linux x86-64. The machine exposed five virtual CPUs on an AMD EPYC 9V74 with a four-CPU quota. Both the server and driver used CPUs 3 and 4. The SDK was 11.0.101 and both .NET and ASP.NET Core were 11.0.1. The [measurement notes](../README.md#reading-the-results) define the process clock, peak RSS and percentiles. These short, closed-loop runs share a kernel and cannot determine capacity under sustained independent arrivals.

To inspect the recorded samples from the repository root, run the following commands.

```sh
python -m bench.paired.report bench/paired/reader/repeat.csv
python -m bench.paired.report bench/paired/reader/matched.csv
```

For a fresh run, substitute two available CPUs if necessary. The reference library was built from 0c8c107 and the new one from 81ef173. Both probes used the same new library as the application boundary checks.

```sh
set -eu
out=$(mktemp -d)
git archive 0c8c107 global.json src/csharp | tar -x -C "$out"
dotnet build "$out/src/csharp/Http11" -c Release -o "$out/old"
dotnet build bench/paired -c Release
dotnet build bench/csharp -c Release
after=bench/paired/bin/Release/net11.0
cp -R "$after" "$out/before"
cp -R bench/csharp/bin/Release/net11.0 "$out/inline"
cp "$out/old/Http11.dll" "$out/before/"
cp "$out/old/Http11.dll" "$out/inline/"
sha256sum "$out/before/Http11.dll" "$after/Http11.dll"
taskset -c 3,4 python -m bench.paired.run --trials 6 --warmup 32 --rounds 128 \
    --before "$out/before/Paired.dll" --after "$after/Paired.dll" > "$out/repeat.csv"
taskset -c 3,4 python -m bench.paired.run --trials 6 --warmup 32 --rounds 128 > "$out/matched.csv"
taskset -c 3,4 python -m bench.allocations "$out/inline" --trials 6 --rounds 256 > "$out/inline.csv"
python -m bench.paired.report "$out/repeat.csv"
python -m bench.paired.report "$out/matched.csv"
```

| Recorded artifact | SHA-256 |
| --- | --- |
| Before Http11.dll | `c87287ef114832f09c3f80f0266e183c6bceb3d0416e90d577cb7ea453b3ee9d` |
| After Http11.dll | `88c1be3f1e1e195a532b51fc850f00f546a1fc9433e24c77d36ea15e8b779405` |
| Shared Paired.dll | `00192cf988e8040564b4bfd8035dbc62108a6a6a55ca95a0b393e241657a1ff0` |

## Does the 64 KiB latency increase repeat?

**It reversed in the next run.** We used the same two assemblies and benchmark executable as above. We also ran two copies of the current build against each other. The table gives median within-pair changes in p99 round-trip time in microseconds. Each cell summarizes six pairs. Negative means lower latency for the build labeled after.

| Lanes | Body | [First comparison](repeat.csv) | [Repeat](ab.csv) | [Identical builds](aa.csv) |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 3 B | −169.8 | −64.1 | −69.3 |
| 4 | 3 B | +44.0 | −259.5 | +16.8 |
| 1 | 64 KiB | +314.9 | −175.2 | −3.8 |
| 4 | 64 KiB | +264.1 | −192.0 | −258.3 |

In the four-lane 64 KiB repeat, the median change was +1,287 µs when the previous revision ran first and −1,991 µs when it ran second. Even identical copies showed a change of −258 µs across all six pairs. These results leave the cause unresolved. We need machines with separate driver and server capacity and a longer run with controlled arrival rates. Each column comes from a separate run. The identical-build column cannot be subtracted as a correction.

The first table on this page reports the median for each build separately. This table computes differences inside pairs before taking their median. For the earlier four-lane small GET, the column medians improved while four of six pairs got worse. The [analysis](../tail.py) exposes both statistics and the individual pairs.

Run after preparing the two hosts in the preceding section.

```sh
cp -R "$after" "$out/identical"
cmp "$out/identical/Http11.dll" "$after/Http11.dll"
taskset -c 3,4 python -m bench.paired.run --trials 6 --warmup 32 --rounds 128 \
    --before "$out/before/Paired.dll" --after "$after/Paired.dll" > "$out/ab.csv"
taskset -c 3,4 python -m bench.paired.run --trials 6 --warmup 32 --rounds 128 \
    --before "$out/identical/Paired.dll" --after "$after/Paired.dll" > "$out/aa.csv"
python -m bench.paired.tail "$out/ab.csv" --control "$out/aa.csv" --pairs
```

## What does pooling save when reads suspend?

The [controlled transport](../../csharp/SuspendedReadProbe.cs) always splits each GET inside Host. It can finish both reads inline, delay the first, delay the field continuation or delay both. Before releasing each fragment it checks that the server task is incomplete and exactly one read continuation is registered. It resumes on the measuring thread, alternates the target on each request and validates the response through closure on request 64.

[Managed bytes per GET](suspensions.csv) include application and connection setup amortized over those 64 requests. Each cell reproduced exactly across four process launches, each with 2,048 warmup and 8,192 measured requests per schedule. Only the specified async method builder attributes were removed from temporary copies.

| Pooling removed from | Inline | First read pending | Field read pending | Both pending |
| --- | ---: | ---: | ---: | ---: |
| None | 528.750 | 538.125 | 538.125 | 538.125 |
| Fill | 528.750 | 650.125 | 650.125 | 762.125 |
| ReadLineBytes | 528.750 | 538.125 | 682.125 | 682.125 |
| RequestLine | 528.750 | 706.125 | 706.125 | 874.125 |
| All three | 528.750 | 818.125 | 962.125 | 1,242.125 |

Why does the split matter? On the first read, RequestLine waits for Fill before entering ReadLineBytes. On the second, ReadLineBytes itself needs to wait for Fill. Removing its pool therefore costs 144 B only when that second read waits. The combined saving is 280 B, 424 B or 704 B depending on the suspension schedule. These numbers measure a warm, single-threaded stream with inline writes. Actual socket reads can resume on another thread and pool hit rates can differ.

```sh
python -m bench.suspended_reads > /tmp/suspensions.csv
python -m unittest bench.test_library bench.paired.test_report bench.paired.test_tail
```
