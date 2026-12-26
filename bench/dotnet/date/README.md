[.NET experiments](../) · [C# CPU investigation](../../csharp/cpu/) · [Issue #295](https://github.com/davidfowl/wirelab/issues/295)

# Should a response writer remember the last Date?

**Keep direct UTF-8 formatting.** A cache saved no managed bytes
at BenchmarkDotNet's reporting precision. A small GET took longer in
both launch orders. On sockets the differences varied with concurrency,
including among identical builds. The cache also moved the compiled
writer outside the existing proof.

## What can a writer reuse?

An HTTP date carries a whole second in UTC. Consider two samples one
tick apart on a .NET clock. The tick lasts 100 ns.

| Sample | Required bytes for this experiment |
|---|---|
| 23:59:59.9999999 | `Thu, 29 Feb 2024 23:59:59 GMT` |
| 00:00:00.0000000 | `Fri, 01 Mar 2024 00:00:00 GMT` |
| 23:59:59.9999999 after a clock correction | `Thu, 29 Feb 2024 23:59:59 GMT` |

[RFC 9110 §6.6.1](https://www.rfc-editor.org/rfc/rfc9110#section-6.6.1)
calls for the best available approximation of message generation time.
[§5.6.7](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.7) specifies
the sender's format. Our local requirement is stricter. Preserve the
29 bytes that the existing writer would format from **the same sample**.

[Kestrel](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/DateHeaderValueManager.cs#L32-L59)
publishes the formatted value and header bytes together on a
[one-second heartbeat](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Infrastructure/Heartbeat.cs#L10-L11).
Its [tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/DateHeaderValueManagerTests.cs#L22-L100)
keep the old string until the next heartbeat, even when simulated time
has advanced ten seconds. We read those tests. We ran WireLab.

The [candidate](Cache.cs.in) still samples the clock for every reply.
It keeps an inline array of 29 bytes and a key on each managed thread.
A hit copies bytes into the current response buffer before any await.
A miss formats into a local array before updating either field. No
timer or shared lock is needed. Thread-local storage has a cost even
when allocation per request stays the same.

## What did the checks catch?

- **Wire compatibility.** Both libraries passed 800 two-request
  pipelines across final status codes 200–599. The original
  [check](../status_prefix/Check.cs.in) failed on the ordinary library
  at 426. We configured a protocol and required the correct Upgrade
  and Connection fields instead of dropping that status.
- **Exact bytes.** [The clock check](Check.cs.in) calls the compiled
  helper with six chosen UTC samples and 16,384 samples across four
  dedicated workers. It compares with independent invariant-culture
  string formatting and checks the two bytes surrounding the destination.
- **Two controlled mistakes.** Reusing the old date whenever the clock
  stayed level or moved backward passed the pipeline check and failed
  at rollback. Omitting the offset from the key also passed the pipeline
  check. It mistook a zero-initialized slot for the first second of
  year 1. This is a boundary control, outside ordinary server uptime.
- **Model.** [Lean](Date.lean) proves equal-second reuse and preservation
  of a valid entry across arbitrary clock movement, assuming coherent
  entries and a correct formatter. It bounds the offset key for the
  .NET tick range and gives a counterexample for a one-tick reversal.
  It does not prove thread isolation or inspect executable code.
- **Implementation link.** The [metadata reader](../../../verification/error_writer/Reader.cs)
  extracted the ordinary timed library and rejected the candidate's
  `Start` method before Lean. It expects an integer local for the
  formatted length. The candidate moves that local and the formatter
  call into a different method. Adopting it would require checking that
  call, the cache access and the bytes copied into the reserved span.
  The [existing proof](../../../verification/error_writer/) stays intact.

## What did it cost?

[The driver](run.py) used the same BenchmarkDotNet assembly with two
Release libraries. `stock` formats the date directly and `span` is
the experimental cache. Each number below is a raw median in µs per
request from five actual iterations after three warmups. We reversed
launch order. The final column gives managed bytes per request in all
four launches.

| Input | Stock 1 | Cache 2 | Cache 3 | Stock 4 | B/GET |
|---|---:|---:|---:|---:|---:|
| Host only | 1.555 | 1.816 | 1.743 | 1.425 | 537 |
| 50 extra fields | 9.565 | 7.995 | 9.380 | 11.188 | 4,938 |
| 4 KiB field | 6.399 | 4.658 | 7.986 | 5.625 | 8,801 |
| One-byte reads | 2.848 | 3.759 | 3.489 | 3.475 | 537 |

These measurements include the [public handler and wire checks](../../csharp/Exchange.cs).
In a separate [eight-pair process run](results/CPU.jsonl) with tiering
disabled, median CPU changes in table order were −2.1%, −14.1%, +7.2%
and −1.9%. The median peak working sets were 53.89 and 53.86 MiB.
The short GET used less CPU in four of eight pairs.

## What happened on a socket?

Each of 128 server processes completed 2,048 warmups and 4,096
measured GETs over loopback. The [client](../../library.py) checks
the Date from one second before the send through the final read,
plus the status, header fields, body and final EOF. It cannot
detect every stale date within that tolerance. The controlled clock
tests above can.

| Clients | Body | CPU | Wall | p99 | Same build p99 |
|---:|---:|---:|---:|---:|---:|
| 1 | 3 B | +6.70% | +2.90% | −6.20% | −20.86% |
| 1 | 64 KiB | +3.17% | +8.49% | +4.00% | +54.30% |
| 4 | 3 B | −1.09% | +0.88% | +13.41% | −14.41% |
| 4 | 64 KiB | −12.10% | −22.29% | −43.39% | −37.46% |

Each percentage is the median of eight within-pair changes, positive
for higher cost. The last column compares [two launches of the same
build](results/aa.csv). [Candidate pairs](results/ab.csv) changed
only the library. The [existing flags](../header_capacity/single/sockets.py)
require a median increase above 5% and at least seven pairs higher
on both CPU and wall time or on p99, respectively. No row met either threshold.
The same-build comparison alone moved p99 by more than 50% for
one workload. Short-lived server processes also include
[compilation work](../../csharp/cpu/). These results leave the
steady-state cost uncertain.

## Reproduce

C# sources at 0a7e7764, experiment at c9960b38. Linux x86-64 with a
shared four-CPU quota, .NET SDK 11.0.101, runtime 11.0.1, server GC
and `DOTNET_PROCESSOR_COUNT=2`. The [assembly hashes](results/builds.json)
match the libraries in the [socket runs](results/sockets.json).
Use the repository root and the pinned BenchmarkDotNet package.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
python -B -m bench.dotnet.date.run --report
lean -DwarningAsError=true bench/dotnet/date/Date.lean
python -B -m bench.dotnet.date.run --check
python -B -m bench.dotnet.status_prefix.run --check
python tools/netns.py python -B -m bench.dotnet.date.run "$(mktemp -d)/results"
```

The first Python command replays the [recorded samples](results/).
The last rebuilds and measures. This host denied private namespaces.
We ran the paired driver with its port lock and one server at a time.
