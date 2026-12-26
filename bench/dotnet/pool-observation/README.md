# How often does a suspended HTTP reader reuse a backing object?

[#159](https://github.com/davidfowl/wirelab/issues/159) extends the [controlled stream experiment](../../paired/reader#what-does-pooling-save-when-reads-suspend) under [#5](https://github.com/davidfowl/wirelab/issues/5). That experiment resumed each fragment on the measuring thread. This one observes three .NET 11 methods over loopback during real continuation registration.

## Three captures

Each capture contains 32 fresh server processes and 9,216 verified GETs. Every connection sends 64 requests, waiting for the exact echo before the next request. In the split schedule the client sends through `Host: exam`, requests a two-millisecond delay and sends the rest. The OS may combine writes. The whole schedule sends the same bytes in a single write per request. Each schedule and connection count has four pairs with alternating build order. Every run includes the initial pending reads.

[First capture](results.jsonl) and [reviewer replay151's independent rebuild](repeat.jsonl) at f4a43e0 used the same application and library hashes. The [third capture](refresh.jsonl) at 3a1c2ea rebuilt both variants after [#157](../../../tests/server/admission/recheck). The pooled results below sum counters across four launches per cell. Reuse counts include only previously observed references in that process and method. Fractions are repeats divided by suspended calls. The disabled control recorded zero repeats in every cell of all three captures.

| Request writes | Connections | Method | First | Repeat | After #157 |
|---|---:|---|---:|---:|---:|
| Whole | 1 | Fill | 247 / 251 | 242 / 247 | 245 / 249 |
| Whole | 1 | RequestLine | 246 / 250 | 243 / 247 | 245 / 249 |
| Whole | 8 | Fill | 1,972 / 2,004 | 1,987 / 2,020 | 2,002 / 2,035 |
| Whole | 8 | RequestLine | 1,972 / 2,004 | 1,988 / 2,020 | 2,002 / 2,034 |
| Split | 1 | Fill | 492 / 496 | 500 / 504 | 489 / 493 |
| Split | 1 | ReadLineBytes | 203 / 249 | 219 / 252 | 206 / 250 |
| Split | 1 | RequestLine | 492 / 496 | 500 / 504 | 489 / 493 |
| Split | 8 | Fill | 3,962 / 3,995 | 4,012 / 4,045 | 3,989 / 4,021 |
| Split | 8 | ReadLineBytes | 1,086 / 2,037 | 855 / 2,031 | 878 / 2,001 |
| Split | 8 | RequestLine | 3,954 / 3,986 | 4,007 / 4,039 | 3,987 / 4,019 |

Whole requests caused zero ReadLineBytes suspensions out of 6,948 pooled calls in each capture. RequestLine first waits for Fill at the start of a request. When the complete head is already buffered, the inner line reader needs no further wait. A split inside Host suspended the line reader on 2,037 of its 6,176 calls with eight connections in the first capture. Of those suspensions, 1,612 completed on a different managed thread and 848 of those reused an object. In the repeat the corresponding numbers were 1,634 and 670. After #157 they were 1,406 and 629. Reuse among these calls varied considerably. No inference about the cause of a pool miss follows from these counts.

This is the [hosted stream path](../../../src/csharp/Application.cs). The application accepts the sockets and passes each stream to `ServeConnectionAsync`. It installs no idle slot, so the recovery read in #157 cannot run here. The single-read bound on Fill is specific to this workload.

## What the counters measure

[Builders.cs.in](Builders.cs.in) delegates to the original pooling builders or the ordinary async ValueTask builders in disposable copies of [Wire.cs](../../../src/csharp/Wire.cs) and [Server.cs](../../../src/csharp/Server.cs). One call can register several awaits. A suspension counts the first registration on that call. The observer checks the private .NET 11 ValueTask backing reference before the caller can consume the result, using a weak table per method and reference equality. A missing reference on a suspended call is an error. A parent can miss a child's suspension if the child finishes before its caller checks completion.

Migration compares the thread entering the method with the one invoking SetResult. The joint count records a repeated reference and a thread change on the current call. It cannot identify intermediate hops, the prior return thread, the cache tier or internal rent attempts. Locks, reflection, extra objects, cold starts, a shared client process and concurrent compiler bootstrap affect scheduling. Client elapsed time includes the requested delays. Do not use these runs to estimate allocation savings, throughput, CPU parity or production pool hit rates. The small-reply performance gate remains open.

## Reproduce

From the repository root on Linux x64 with SDK 11.0.101 and runtime 11.0.1, use ephemeral loopback ports. The pilot rebuilt the consumer for each library, producing different application hashes. The published command uses one application DLL for both. It checks every status, date syntax, target echo, final EOF, handler count and server outcome. The server starts all its reads before releasing the clients.

```sh
source env.sh
cd bench/dotnet/pool-observation
python -m unittest test_run
python run.py --replay results.jsonl
python run.py --replay repeat.jsonl
python run.py --replay refresh.jsonl
work=$(mktemp -d)
python run.py --keep "$work/run.jsonl"
```

The independent reviewer found five impossible records accepted at f4a43e0. Replay now bounds Fill calls by input bytes and awaits by suspensions, requires a child read for each field refill and parent wait, and accounts for every initially pending socket before permitting reuse. The refresh exposed four more impossible summaries. For example, if 61 calls to RequestLine suspend and they register 62 awaits, one request needs both a direct wait and a suspended nested line read. Zero suspended line reads would contradict the parent count. The new checks also reserve each initial read for its own connection. All three captures pass the stronger replay and all eight tests pass. The files summarize observations. Replay checks consistency and cannot authenticate a capture.
