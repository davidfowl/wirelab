# Who owns the bytes during a C# exchange?

[#307](https://github.com/davidfowl/wirelab/issues/307) compares private API changes on
[6c69676](https://github.com/davidfowl/wirelab/commit/6c69676d899bb72f1bb67a975ecb9e6ab592056e).
These patches apply only in temporary builds. No public API or shipped behavior changes.

**Keep the owner at the call site.** Use a span for synchronous parsing or
formatting. A bounded memory slice can cross an await while the caller holds
the lease. Publish an owned value once when the caller can retain it.

## Server

A borrowed handler can only inspect the request during its callback.
Its echo can still be in flight afterwards. For a positive fixed length
that fits in the unread window, both trials keep admission, Continue,
BeginPayload, AdvancePayload, cancellation and deadline checks. Only the
borrowed route skips Pump and body staging. It consumes exactly the declared
bytes. No refill or return is allowed through the last write.

Median managed B per checked request in [samples.csv](samples.csv)

| Case | Requests per connection | Current | Slice on Wire | Slice passed to dispatch |
|---|---:|---:|---:|---:|
| Empty | 64 | 229.875 | 230.125 | 229.875 |
| 3 B | 1 | 680 | 544 | 528 |
| 3 B | 64 | 309.875 | 158.125 | 157.875 |
| 4 KiB | 1 | 4,768 | 544 | 528 |
| Split 3 B | 1 | 680 | 696 | 680 |
| Chunked 3 B | 64 | 389.875 | 390.125 | 389.875 |
| Retainable 3 B | 64 | 397.875 | 398.125 | 397.875 |

Reject [the connection field](borrow.patch). Even a split request paid
16 B per connection. [Passing the slice](direct.patch) saved 152 B per
small complete request and 4,240 B for 4 KiB. An echo may still copy
into a combined output write. The extra dispatch parameter can increase
the cost of suspended operations. The synchronous rows cannot measure
that. Session grew 516 bytes of machine code. Preserve a single authority
check and dispatch contract if pursuing this variant in production.

At 4 KiB the paired process CPU change was −22.4% with five wins in eight
rounds and 8.8% median absolute variation between identical builds.
At 3 B over 64 requests the figures were −7.9%, five wins and 20.6%
variation. Split and retained controls moved +2.8% and +17.8% with
8.1% and 36.0% variation. Repeat under suspended, mixed socket traffic
before deciding on CPU, p99 or retained memory.

[Hold.cs](Hold.cs) forces a separate 8,140 B echo write to remain pending
with the start of another request in the same read. It checks the slice identity, bytes,
budget and read count during the hold, then checks refund and the successor
with and without cancellation. All three builds passed.

## Client

| Reply | Current B | Status only | Transfer only | Both |
|---|---:|---:|---:|---:|
| Fixed, OK | 1,032 | 976 | 1,008 | 952 |
| Fixed, 4,096 character reason | 9,216 | 976 | 9,192 | 952 |
| Chunked, no trailers | 1,112 | 1,056 | 1,088 | 1,032 |
| One trailer | 1,368 | 1,312 | 1,328 | 1,272 |
| Four trailers | 1,704 | 1,648 | 1,616 | 1,560 |

* [Status](status.patch) awaits LineBytes and calls
  `Status(ReadOnlySpan<byte>)` before the next read. Keep the whole line
  scan, budget and status checks. Only eight version bytes need the
  existing character table adapter. A 4,096 character reason saved 8,240 B
  and 47.2% paired CPU with ten wins in ten, following 46.5% in the
  [first run](first.csv). The short fixed case saved 56 B with 11.2%
  lower paired CPU against 12.4% control variation.
* [Transfer](transfer.patch) publishes the already owned HttpField array
  from ReadTrailers. Retained replies stay valid. Removing Array.ConvertAll
  saved 24 B even on an empty section here. Never use a pooled array for
  a public result. Keep BodyBuffer.Retain for buffered bodies.
* [Upload](upload.patch) lends a cleared 8 KiB output block after the
  head write and Expect gate. The source and transport each finish before
  the next use. The writer gets Memory across awaits and
  `FrameChunk(Span<byte>, int)` returns a start offset. The receive buffer
  stays independent. Join the writer on cancellation and early replies.
  Oversize heads still require replacement. Small heads were measured.

[Pool events](pool.csv) for fixed 1,024 B and chunked 8,180 and 8,181 B
showed three → two rentals and peak outstanding capacity of 24 → 16 KiB
in every case. The listener tracks shared byte rentals of 8 KiB or more,
checks matched returns and runs separately. This measures neither pool
retention nor RSS. All three cases still allocated 1,176 B per exchange.
Clearing storage before use and at disposal still costs bandwidth.
CPU changed from −1.7/−4.9/−5.9% in the first run to +6.5/+36.6/+11.8%
in the second with 30.0/43.4/14.6% control variation. No upload speed claim.

## Evidence and limits

[FullOpts output](codegen.csv) records method sizes and calls from the
exercised paths. Async rows measure MoveNext. The client trial no longer
compiled the Line state machine on these paths and lost the ConvertAll
call. Status itself grew from 214 to 319 bytes. FrameChunk shrank from
405 to 376 bytes. Size alone cannot establish CPU savings.

The [existing Kestrel comparison](../borrowing/README.md) cites the pinned
[parser](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpParser.cs#L261-L350)
and [split input tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpParserTests.cs#L335-L374).
The transferable idea is a short borrow with a fallback for incomplete
input. We used that comparison, without running Kestrel or assuming the
same body lifetime.

The [checks](check.sh) cover client upload refusal and cancellation,
pipeline reuse, fields, early hints, close delimiting, body admissions,
pending writes and deadlines. The exact CIL signatures and proofs were
not changed or qualified. Rebind and run the verification tools including
ordinary_path, source-read, caller and EOF before considering a production
change. A separate network run must check latency, working set and CPU.

## Reproduce

Linux x64, Xeon Platinum 8573C, SDK 11.0.101, runtime 11.0.1, server GC,
two logical processors. Run at the recorded baseline with this directory
copied in. The measured sources did not change through f27b944. Choose
available cores for taskset. Run from the repository root.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
out=$(mktemp -d)
python -m bench.representations.ownership.run "$out" build
bash bench/representations/ownership/check.sh "$out"
taskset -c 2,3 python -m bench.representations.ownership.run "$out" pool > "$out/pool.csv"
taskset -c 2,3 python -m bench.representations.ownership.run "$out" run --first > "$out/first.csv"
taskset -c 2,3 python -m bench.representations.ownership.run "$out" run > "$out/samples.csv"
python -m bench.representations.ownership.report "$out/first.csv"
python -m bench.representations.ownership.report "$out/samples.csv"
python -m bench.representations.ownership.codegen "$out" > "$out/codegen.csv"
python -m unittest bench.representations.ownership.test_report
```

Each process warms 2,048 exchanges per case then checks 16,384, with
tiering disabled. The raw rows contain batch totals. Process CPU includes
the two synchronization messages around the measured loop. Wall time and
current-thread allocations cover the loop. All I/O completes synchronously
in the timed probes. The client repeats sends on one connection. Server
batches use one or 64 requests per connection. Rotate build order forward
and back, including a second run of the identical binary. Compare medians
of paired CPU ratios with the median absolute offset of that control.
A compiler build and other checks shared the machine. Treat CPU as
exploratory. Tests check recorded medians, sample balance, pool accounting
and generated call sites. They do not assert timings on new hardware.
