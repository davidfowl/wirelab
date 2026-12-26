# What does cancellation cost an existing caller?

[WireLab #215](https://github.com/davidfowl/wirelab/issues/215) added an overload
that lets a producer cancel a pending write. This probe keeps calling
`HttpResponseBody.WriteAsync(payload)` **without** a per-write token. It
tests whether the extra state also costs memory on the original path.

All six measured batches per case agreed on Linux x64 with SDK 11.0.101.

| Library | Immediate B/op | Suspended B/op |
| --- | ---: | ---: |
| Original at `efbe8af` | 0 | 168 |
| Cancellable overload at `8a2255a` | 0 | 216 |
| Same overload with a pooled `SendAsync` | 0 | 0 |

Adding cancellation increased the cost of suspending an existing write
by 48 bytes. Reusing the suspended frame removed that recurring allocation
in this schedule. The pooled library's `src/csharp` Git tree was
`580b33af20071104dec147de23e5232d550ff820`.

## Compare revisions

From the repository root with Python 3.12, the pinned .NET 11 SDK and a
Git checkout containing the revisions, run

```sh
source env.sh
python -B -m tests.server.duplex_progress.allocations.run efbe8af 8a2255a HEAD
```

Replace `HEAD` with the revision to compare. The [runner](run.py) accepts
commits or tree IDs and prints each resolved tree. It extracts only
`global.json` and `src/csharp` into temporary directories. Each build gives
the [probe](Program.cs.in) internal access to the writer constructor.
The first revision builds the driver using the [existing project](../../../../bench/dotnet/pool-observation/Probe.csproj).
Every launch uses that driver with the selected library. The revisions
must have compatible .NET 11 APIs.

## What counts as an operation?

One operation borrows a 64 KiB array for one chunk. The stream checks
the exact chunk header, array and slice identity, trailing CRLF, token and
thread. In the immediate case all three writes complete synchronously.
In the delayed case only the payload suspends. The caller observes a
pending operation and signals a reusable `IValueTaskSource` on the same
thread. The continuation runs inline. The probe checks one registration
and one result consumption for each delayed payload.

Each revision runs twice, first in argument order and then in reverse.
Every process advertises two logical processors to .NET and disables
tiered compilation. Each case reuses a writer, warms up for 4,096 calls,
then records three batches of 32,768 calls. The counter is
`GC.GetAllocatedBytesForCurrentThread()`. One-shot setup and printing
happen outside the samples.

This isolates recurring managed allocations on a single thread. It
excludes the opt-in linked token, cross-thread pool behavior, socket
buffers and request setup. It cannot establish a speedup or a bound on
process memory. See the [duplex schedules](../) for cancellation, lease
lifetime and transport progress.

## What changed?

.NET SDK 11.0.101 on Linux. Both launch orders gave the same count in
all six measured batches per cell. The pooled revision's `src/csharp`
Git tree is `f76a47505a47fff320f368025da171a904ae5945`.

| Producer | Immediate B/write | Delayed B/write |
| --- | ---: | ---: |
| [Original](https://github.com/davidfowl/wirelab/commit/efbe8affd2ba6cfe5e678ddf040f990cec6b19a8) | 0 | 168 |
| [First cancellable implementation](https://github.com/davidfowl/wirelab/commit/8a2255aa715d8a1ce8ca8918c91eba86529e6a25) | 0 | 216 |
| Pooled outer write | 0 | 0 |

The original transport write already pooled its suspended state. The
outer `SendAsync` still allocated when the borrowed payload suspended.
The first implementation added 48 bytes to that path even when the
application supplied no cancellation token. Reusing the outer state on
`GetResult` eliminated recurring allocations in this schedule. The
[transport measurements](../../../../bench/dotnet/write-pool/) separately
test what happens when the continuation moves between threads.
