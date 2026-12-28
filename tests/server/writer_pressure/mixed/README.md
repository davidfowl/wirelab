[Writer pressure](../) · [Resource limits](https://github.com/davidfowl/wirelab/issues/4)

# Can a small upload finish while two downloads are paused?

Yes, with enough space for the current piece of each download. Previously,
lowering the Blood upload limit also lowered the amount of output that
could wait without a worker. With two slow clients, both workers could be
busy until a write timed out.

[Blood](../../../../src/blood/README.md#sizing-pending-responses) and
[native Rattle](../../../../src/rattle/README.md#sizing-pending-responses)
now let a listener choose a different allowance for pending responses.
This test gives each two workers and 131,090 bytes for waiting replies.
Each intermediate chunk costs 65,536 bytes plus seven for `10000\r\n`
and two for `\r\n` (RFC 9112 §7.1). A first or last piece can need more.
[C#](csharp/Program.cs) uses an asynchronous response writer and its
normal connection limit. It has no equivalent worker setting.

## What must happen?

1. Pause two 8 MiB responses after their heads. Pipeline another GET on
   each connection. Check that both server send queues contain bytes.
2. Reserve all four upload bytes with `Expect: 100-continue`. After 100,
   send one byte. A competing four-byte upload must receive 503 first,
   without an interim grant (RFC 9110 §10.1.1 and local overload policy).
3. Finish the upload and reuse that connection for a second four-byte POST.
   It must get 100 and succeed. Allow one second for steps 2 and 3 together.
4. Check both queues again. Resume and verify all 128 chunks per response,
   both terminating chunks, both pipelined replies and both EOFs. A fresh
   GET must succeed within one second (RFC 9112 §§7.1, 9.3).

In the controls, both native worker pools inherited four bytes for waiting
output. Neither returned a byte to the upload within one second. Both
downloads still had queued output. The driver stops those control processes
at that point. The 20-second write deadlines stay unchanged.

## What did we measure?

[Recorded observations](results.jsonl) on Linux loopback. Upload time
includes connection setup, driver scheduling and the memory sample.
CPU covers server threads during that same interval. PSS is proportional
set size in KiB, sampled after the refusal and after the recovery GET.

| Host | Upload sequence | Fresh GET | CPU | PSS held | PSS after |
| --- | ---: | ---: | ---: | ---: | ---: |
| Blood | 54.52 ms | 0.52 ms | 10.64 ms | 1,717 | 1,729 |
| Native Rattle | 43.16 ms | 0.51 ms | 0.65 ms | 5,572 | 5,580 |
| C# .NET 11 | 49.15 ms | 0.42 ms | 13.59 ms | 35,696 | 36,550 |

One cold sequence per host tests progress. The adapters differ in reporting,
runtime startup and scheduling. These numbers cannot rank implementations,
identify peak memory or show steady-state retention. Queue samples only
cover the instants observed. Each socket had at least 3,965,021 bytes queued
at both observations, outside process PSS.

[Vigil](../../../../spec/vigil/mixed_replies.vigil) checks order on each
successful trace. It models two worker slots and two fitting pieces. Only
the observed order applies to C#. The driver checks the clocks, socket
identities and bytes. Neither observes the internal byte counters.

## Reproduce on Linux

From the repo root, with the pinned tools and .NET 11, run

```sh
source env.sh
scripts/ci/vigil.sh
(cd tests/server/writer_pressure/mixed/blood && blood build -o mixed)
dotnet build tests/server/writer_pressure/mixed/csharp -c Release
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
python -B -m tests.server.writer_pressure.mixed.run
```

The runner checks the Rattle executable against the adjacent verdict.
It prints one JSON record per host. A failure exits unsuccessfully.
The recorded run used the audited native Bazel actions with cached
dependencies and four logical processors configured for .NET.

## Does the next listener get the upload credit back?

[All 48 forced stops](stop.jsonl) returned all four bytes. We kept
one process, one port and one shared request budget for 17 consecutive
listener generations per library. A successful restart alone could hide
a leak if it created a fresh budget.

Each listener served a four-byte POST. For the first 16 generations we
then paused both downloads, stopped a second upload after its first byte
and checked that a competitor got 503. The host reported zero free bytes.
We asked it to stop with one second of grace. The clients stayed connected
until the host reported its outcome.

After each expiry the driver required all of the following.

- The listener reported `TimedOut` between 1,000 and 2,000 ms after the
  stop command. The host counted one completed exchange, three cancellations
  and one overload, five total. It reported four available bytes.
- None of the three original socket inodes remained in the server's
  descriptor table. The uploader saw EOF after its 100. Both readers
  received a strict prefix of the expected chunk stream without a last
  chunk or a pipelined reply (RFC 9112 §§7.1, 8 and 9.3).
- The replacement started with four free bytes. Its first four-byte POST
  finished within one second after readiness. Generation 17 also answered
  a pipelined GET, then drained with two completions.

| Library | Forced stop range, ms | Slowest replacement request, ms | Median server CPU during stop, ms |
| --- | ---: | ---: | ---: |
| Blood | 1,000.67–1,014.33 | 4.61 | 1.76 |
| Native Rattle | 1,000.65–1,028.10 | 30.51 | 1.44 |
| C# .NET 11 | 1,001.44–1,032.71 | 19.65 | 55.71 |

Stop timing includes the control pipe, timer scheduling, worker retirement
and delivery of the report. A late observer could hide early cancellation.
[Vigil](../../../../spec/vigil/mixed_stop.vigil) checks the balance, counts
and ordering across generations. The driver checks the time window against
the monotonic clock. These finite schedules do not cover every stop race.

### Why check the lower bound too?

The first run passed. An [independent run on the earlier C# library](early.jsonl)
reported expiry at **997.401 and 997.363 ms**. A [diagnostic run](early-pages.jsonl)
also recorded early stops, including 995.854 ms. It contains only the 16
forced stops because an error in the recording script interrupted the final
generation. We corrected the script and retained the failure.

[EarlyGrace.cs](csharp/EarlyGrace.cs) lets a timer wake at 750 ms. The
previous listener cancelled its handler immediately. The corrected listener
checks elapsed time from the original stop, requests 250 ms more, and on a
second wake at 999.5 ms requests one millisecond. A wake at 1,000 ms cancels
the handler. This demonstrates the failure mechanism without identifying
why the original runtime woke early.

[Lean](Grace.lean) checks the decision for arbitrary natural elapsed ticks
and a list of early wakes. A positive remainder rounds up by less than one
millisecond. The proof assumes exact arithmetic and an accurate clock.
The C# clock, floating-point conversion, timer delivery and callback lifetime
remain outside the proof. Delayed dispatch can still postpone cancellation.

### What stayed in memory?

In the [C# mapping repeat](pages.jsonl), proportional set size rose from
46,828 to 64,638 KiB between stops 12 and 13. The existing [mapping
classifier](../../../../bench/deployment/footprint/memory.py) assigned
17,584 KiB of that change to `other`. This includes anonymous memory.
It does not identify a GC object, native allocation or leak. Separate
rollup and mapping samples can differ due to timing and per-region rounding.

The [restart measurements](../../../../bench/deployment/footprint/mixed/)
now separate likely native allocator pages from the managed heap. The
large step recurred in the native mappings. After collection and trim,
the inspected Wire fields held no nonempty buffers in the four heap walks.
The [1,000-connection target](https://github.com/davidfowl/wirelab/issues/296)
remains open.

After the builds above, run these from the repository root on Linux.

```sh
lean -DwarningAsError=true tests/server/writer_pressure/mixed/Grace.lean
dotnet tests/server/writer_pressure/mixed/csharp/bin/Release/net11.0/Mixed.dll --early-grace
python -B -m tests.server.writer_pressure.mixed.stop
python -B -m tests.server.writer_pressure.mixed.stop --csharp-pages
vigil/bin/vigil mutants spec/vigil/mixed_stop.vigil
```
