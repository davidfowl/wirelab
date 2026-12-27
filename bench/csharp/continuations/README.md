# What does waiting for the next request allocate?

[Memory #296](https://github.com/davidfowl/wirelab/issues/296) · [Raw trials](trials.csv) · [Allocated bytes](allocated.csv)

**We removed 96 bytes from every GET by moving one line, and a Native AOT server with 1,000 connections now holds 34 MiB instead of 38.** It was lower in all five rounds. CPU did not rise.

A small GET allocated 520 bytes. Samples of the allocations put them here:

| Bytes, about | What |
|---:|---|
| 210 | Two objects of 104 and 96 bytes that keep a suspended call |
| 90 | The request |
| 70 | The response |
| 90 | Two strings |
| 40 | The array of fields |

When a connection waits, the runtime saves each caller on the way to the read. We had three: the session, the method that reads a line, and the method that reads the socket. The middle one did nothing before the first byte. The [session](../../../src/csharp/Server.cs) now waits itself, and calls for the line when there is something to read.

## Results

| | Before | After |
|---|---:|---:|
| Bytes allocated for a GET, all fields kept, 4 open | 520 | 424 |
| Bytes allocated for a GET, no fields kept, 1,000 open | 496 | 398 |

Medians of five rounds, 27 December 2026. The old build ran twice in each round, and both runs are shown. PSS while the connections are still open.

| Build, connections open | MiB before | MiB after | CPU µs/GET before | CPU after | p99 µs before | p99 after |
|---|---:|---:|---:|---:|---:|---:|
| Native AOT, 1,000 | 37.7, 37.6 | **33.8** | 13.7, 13.7 | 13.6 | 168, 164 | 163 |
| Native AOT, 4 | 6.8, 6.9 | 6.8 | 12.2, 12.3 | 11.9 | 181, 180 | 173 |
| JIT, 1,000 | 84.6, 84.4 | **78.4** | 15.7, 15.5 | 14.9 | 168, 162 | 165 |
| JIT, 4 | 57.5, 60.3 | 59.8 | 13.1, 13.1 | 12.8 | 181, 180 | 193 |

- **With 1,000 connections both builds held less in every round.** AOT held 10% less and JIT 8%, by the median ratio within a round.
- **With four connections nothing changed.** The p99 of the JIT build was higher in three rounds of five and lower in two.
- CPU was 1% to 3% lower. That is too close to the difference between the two old runs to call it faster.

Most of the 34 MiB is still objects nobody uses any more. nginx with four workers holds 10.

## What had to stay the same

The line reader answers 400 when a client leaves in the middle of a request. A client that leaves between requests gets no answer. So the wait must be outside the line reader, and there are two of them, because [one empty line](../../../spec/STREAMING.md#does-crlf-by-itself-start-a-request) may come before a request. [HeadEOF](../../../lean/HeadEOF.lean) proves which reads may end silently. It now reads the two waits from the compiled session. [Its check](../../../evidence/check-head-eof.py) moves each wait in turn and sees both the proof and the reply change.

[An earlier experiment](../../deployment/heap/sustained/parked) had tried this step on its way to a larger one, which also splits the session in two. We took only the first. The larger one needs more of the proofs rebuilt.

## Limits

One machine, loopback, seconds per server and a store with one item. The bytes come from the runtime's own count over 300,000 checked GETs. The table by type comes from about 1,500 samples, so treat it as a rough division.

## Run it

Linux 6.18, 4 CPUs of an Intel Xeon at 2.10 GHz, .NET SDK 11.0.101. Before is 61ffac65.

```sh
source env.sh
python -m bench.deployment.smallest.client "$out/load"
dotnet build bench/csharp/continuations -c Release
python tools/netns.py python -m bench.csharp.continuations.measure bench/csharp/continuations/bin/Release/net11.0/Allocated.dll "$out/load"
```

For the trials publish the store from both revisions as [the memory page](../../deployment/smallest#run-it) shows, and give its runner one entry for each folder and a second for the old one.
