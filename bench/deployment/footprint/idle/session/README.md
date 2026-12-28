# Does a smaller connection loop make the server smaller?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Commands](commands.md) · [Idle arrays](../duration/)

**Keep the current C# loop.** We saved 304 bytes per idle connection
on the .NET 11 JIT. When a GET suspended partway through a field the
candidate allocated **419.375 extra bytes per request** in every round.
The same source change can save memory at one instant and cost more
over the life of the connection. Ordinary Native AOT GETs did pass
both paired gates, with **17.08% less end memory**. Keep that result
as a target for the next design.

## Where do the bytes go?

The [shipping Session](https://github.com/davidfowl/wirelab/blob/90329ad4a6529c8af811299b0943bd151653144e/src/csharp/Server.cs#L742-L772)
contains the request loop, header parsing, dispatch and reply handling.
The runtime can suspend that method while it waits for the very first
byte. Our [private build](edit.py) waits in a smaller loop. After Fill
returns it calls ExchangeStep for the rest of one exchange. An inline
call can finish without a second continuation.

```text
Waiting between requests                    After the next G arrives
stock   Fill → Session (448)                … → RequestLine → Session (448)
step    Fill → Session (144)                … → RequestLine → ExchangeStep (416) → Session (144)
```

These are [shallow continuation sizes](heap/) in bytes. At 1,000 peers
that is 304,000 fewer bytes at idle and 112,000 more after G. All 16,000
GETs passed. Diagnostic process memory was higher for the candidate in
all four pairs. The earlier [nonempty read observations](../duration/)
remain open even though this series had empty destinations at every
idle checkpoint.

In a [separate controlled stream](fragment/), a connection serves 64 GETs.
When just the first read suspended, allocation fell from 404.125 to
399.500 bytes per GET. Waiting inside Host instead raised it from
580.125 to 999.500. Both reads suspending gave the same increase.
A benchmark that only delivers complete heads would miss that cost.
All 4,718,592 measured requests passed.

## Did ordinary Native AOT traffic benefit?

The [paced trials](trials.jsonl) used 1,000 senders on 1,024 slots.
Each sender got a warmup, 96 GETs in waves 50 ms apart and a final
reuse GET. All 2,156,000 replies passed across 18 ordinary launches
and four diagnostic launches. Six rounds covered every order of stock,
step and the same stock binary again. No throttled periods were
recorded during the measured groups.

| Median of six runs | Stock | Step | Repeat |
| --- | ---: | ---: | ---: |
| End PSS, MiB | 15.17 | 12.99 | 15.71 |
| Server CPU, µs/paced GET | 12.21 | 11.78 | 12.22 |
| Client CPU, µs/paced GET | 17.56 | 17.17 | 16.93 |
| GET/s at this pace | 20,144.5 | 20,139.5 | 20,146.5 |
| Dispatch p99, ms | 25.80 | 33.82 | 27.31 |
| Exchange p99, ms | 29.45 | 16.65 | 20.40 |
| Scheduled p99, ms | 69.76 | 59.11 | 78.49 |
| Late waves across all six runs | 15/576 | 14/576 | 14/576 |

The paired decision uses the change from the mean of both stock
launches in each round, then takes the median. Step beat both controls
on end process memory in all six rounds. Median server CPU fell 2.88%,
but individual changes ranged from −10.90% to +10.23%. Including setup
and sampling after drain, CPU fell 4.52% and memory fell 17.62%.
The baseline CPU spread reached 14.02% during paced GETs.

Exchange starts at the client write. Scheduled latency includes late
release and dispatch. Five of step's 14 late waves took less than the
wave budget after release. Lean and Python agreed on 2,112 wave
decisions and both pairs of gates. This paced run cannot rank peak speed.

Diagnostic allocation ranges overlapped at 408.90–412.12 B/GET for
stock and 409.95–411.08 for step. After collection with peers open,
managed memory was 3.003–3.051 MiB and 2.643–2.654 MiB respectively.
The process difference persisted after peers left. The live connection
frames alone cannot explain that. The short JIT census and paced
Native AOT trial also differ in history, collectors and instrumentation.

## How did reuse survive the split?

[Kestrel's processing loop](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.cs#L648-L681)
can read repeatedly before it decides whether a request is complete.
Its [keep-alive test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/RequestTests.cs#L1520-L1559)
checks that a second POST succeeds after the application ignores the
first body. We read the pinned source and test. We ran our own two
POSTs and a pipelined GET pair. RFC 9112 §9.3 requires consuming the
request body or closing the connection. Counting just one successful
response would miss an early close.

ExchangeStep returns zero to stop. It returns the **updated** request
count to continue. The first success starts at zero. Returning the count
from before the update would turn that success into a close. This
distinction is invisible to a test that opens one socket per request.

The [compiled control](negative.py) returns the pre-debit value on
success. Stock and step both dispatched twice and sent two 200s for
each pair. The control dispatched once and sent one 200 for each.
The compiled shape check also rejected the altered instruction count.
That rejection alone would say nothing about the missing response.
The Lean example shows exactly why zero is ambiguous in the alteration.

### What is proved?

[Step.lean](Step.lean) uses the actual Admit, AllowReuse and Debit
instructions from both compiler inputs. With the same stop decision
and an admitted counter, decoding the result agrees with stopping or
continuing with one debit. For an arbitrary list of otherwise reusable
requests the quota-only models serve the same prefix, at most 1,000
requests starting at zero. Local limits, a peer close or a shutdown
can shorten the real exchange.

The [instruction check](proof.py) inspects the loop's counter input,
await, return test and branches. In the helper it checks the five
terminal stores, the successful return and the single debit site.
It follows ordinary edges from the entry and handler roots, treating a
leave as reaching its target on successful cleanup. A continuation
must cross the update once. [Decoded controls](test_proof.py) challenge
the branch, result store, terminal value and paths around the debit.
The shipping request-line caller check rejected the candidate's
Session because parsing moved. Applying the same check to the helper
matched the expected projection and empty-line handling. The general
verifier for the shipping loop is unchanged.

This assumes the decoder, symbol names, model correspondence, .NET
await semantics and the same stop decisions. It does not establish
equivalence of the two exception regions, cancellation registration
ownership, cleanup, scheduling, request parsing or generated native
code. The split is an experiment. Applying it to the library would
require reconnecting the other Session proofs.

### What ran?

Both Native AOT hosts passed 535 EOF cases and 45 field and reuse GETs
each. The [consumer checks](check.py) used the managed DLLs supplied
to the native compiler. Both passed 20 groups including deadlines,
cancellation, request and response bodies, handoff lifetime, retirement
and blocked handlers. Both passed the parked schedules and the
16-handler progress check. A four-slot control timed out at four
handlers as expected. The pinned tests built with 20 CS8632 nullable
annotation warnings.

### Independent replay

In a fresh export of [c14f5b15](https://github.com/davidfowl/wirelab/commit/c14f5b15),
`admission_gap_reviewer` reproduced the three reports, heap checks,
decoded controls and quota proofs against the measured compiler inputs.
The reviewer also pointed out that an extra branch straight to the return
load could evade the debit check. The follow-up checks all entries to
that load and rejects a deliberately added bypass. The reviewer did
not rebuild the servers or repeat the load.
