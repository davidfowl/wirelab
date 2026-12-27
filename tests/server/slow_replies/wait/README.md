# Should Blood give up a blocked writer sooner?

[Issue #291](https://github.com/davidfowl/wirelab/issues/291) · [Where the small GET waits](../dispatch/) · [Listener contract](../../../../spec/CONNECTIONS.md#what-if-the-client-reads-slowly)

**Keep the current wait.** Neither alternative consistently helped
a new client during a burst. Both left substantially more memory
resident after serving large replies to clients that read promptly.

## One decision after a short write

[Blood](https://github.com/davidfowl/wirelab/blob/a1b4e4ad/src/blood/idle.blood#L111-L150)
keeps the offset after a partial write. On a full socket the worker
clears the old writable notification and tries once more. What should
it do if the second attempt also blocks?

| [Build](build.py) | Wait before offering the reply back to the listener |
|---|---|
| Ordinary | Initially up to 1 ms. After sending at least 64 KiB, up to 100 ms if another worker appears free, otherwise up to 1 ms. |
| Glance | Cap each earned wait at 1 ms. |
| Park | Skip the local poll and try to park immediately. |

Only the ordinary build implements the documented policy of waiting
like a slow upload. The two experimental builds change writes alone.
All preserve the retry, deadline accounting, parking limit, oversized
fallback, pipeline and store lock. The spans bound the requested
poll time. They cannot bound scheduling delay.

The pinned [nginx write filter](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_write_filter_module.c#L295-L350)
keeps the unsent chain, can post another write event after progress
and returns NGX_AGAIN with bytes outstanding. That is a useful example
of preserving a cursor while returning control. Its [keepalive checks](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_keepalive.t#L92-L97)
count repeated requests. Our checks also verify every byte behind
an interrupted first write. We read those sources. This experiment
runs Blood only.

## What happened to the clients?

Eight rounds with four launches in balanced order. The two ordinary
columns use the **same executable**. All medians below are per launch.
Client and server shared CPUs 0 and 1. Other work ran on this host.

| Fresh GET after 20 pipelined pairs of requests | Ordinary | Repeat | Glance | Park |
|---|---:|---:|---:|---:|
| [300 ms pause](paused.jsonl.gz), latency in ms | 0.263 | 0.278 | 0.361 | 0.596 |
| [Immediate](immediate.jsonl.gz), latency in ms | 58.715 | 91.727 | 82.407 | 89.203 |
| Immediate, server CPU ms through drain | 750 | 690 | 780 | 810 |
| Immediate, time to drain after the probe in ms | 1,032 | 975 | 956 | 907 |

All 64 probes met the strict one-second limit. Every large reply
and its pipelined successor checked out across 1,280 pairs. We time
the probe from starting the exchange through checking its body.
The separate client clocks show up to 14.751 ms of extra wake delay
after the pause and up to 1.02 ms setting up the connection. Process
CPU uses 10 ms ticks and includes serving the other clients.

With no pause, parking beat both ordinary probes in just one round
and lost to both in five. It drained faster than both in five. Timing
varies enough that the two ordinary medians alone differ by 33 ms.
The [earlier misses](../) still count.

## What happened to prompt readers?

Four senders used the [scale client](../../../../bench/scale/main.go)
to verify 1,990,400 timed replies after warmup. Each cell gives median
server CPU in µs per checked GET and median client p99 in ms. The
client's p99 includes checking the bytes. The CPU window includes redials.

| Body | Ordinary | Repeat | Glance | Park |
|---|---:|---:|---:|---:|
| [3 B](3B.jsonl.gz) | 10.45 / 0.257 | 10.82 / 0.229 | 10.84 / 0.244 | 10.50 / 0.220 |
| [64 KiB](64KiB.jsonl.gz) | 24.04 / 0.769 | 22.76 / 0.659 | 24.67 / 0.694 | 22.76 / 0.588 |
| [1 MiB](1MiB.jsonl.gz) | 296 / 3.53 | 304 / 3.56 | 299 / 3.51 | 285 / 3.39 |
| [6 MiB](6MiB.jsonl.gz) | 2,552 / 30.04 | 2,335 / 24.32 | 2,532 / 28.23 | 2,768 / 35.11 |

The 6 MiB case delivered 372 and 392 GET/s on ordinary, 366 on
glance and 354 on park, rounded to whole GETs/s. Both alternatives
used more memory at the end than both controls in all eight rounds.
We repeated with [two waves per process](quiet.jsonl.gz), each with
50 warmup and 200 measured requests. The clients exited between waves.
We sampled the server again one second after each exit.

| Process PSS, MiB | Ordinary | Repeat | Glance | Park |
|---|---:|---:|---:|---:|
| End of original 6 MiB run | 56.25 | 56.25 | 92.31 | 110.20 |
| Quiet after first wave | 56.31 | 56.25 | 92.31 | 104.20 |
| Quiet after second wave | 56.31 | 56.25 | 110.26 | 116.28 |

The separation held in all eight rounds at both quiet points. PSS
counts resident process pages proportionally and excludes kernel
socket memory. We cannot infer how many live reply buffers remain
or whether an allocator is retaining free pages. A useful next test
would join the worker that created each buffer with the worker that
released it, then sample allocator reuse across waves.

## What did verification establish?

* [Lean](Cursor.lean) proves that each two-slice offer is a prefix of
  the remaining serialized head, body and tail. An induction over any
  finite sequence of pauses and successful partial sends proves the
  emitted bytes followed by the remainder equal the original suffix.
  It assumes stable bytes, correct saved offsets, a transport accepting
  the reported prefix and lengths that fit the machine arithmetic.
* [A native comparison](cursor.py) extracts the pinned Blood selection
  expressions and replaces the send operation with a recording sink.
  All 750 nonterminal offsets across head, body and tail lengths zero
  through four matched Lean byte for byte. Rewinding the tail produced
  exactly 150 differences. This links the expressions to the theorem
  on small examples. It leaves compilation, host IO and the general
  correspondence as assumptions.
* [TLA+](Wake.tla) models one writer, a watch and a willing reader.
  Each read frees one part. The first reply has two parts, followed by
  one pipelined reply (RFC 9112 §9.3.2). Events can coalesce or arrive
  late. With atomic table operations and weak fairness for reader,
  watcher and worker, TLC verified order, preservation of wakeups,
  progress and absence of deadlock in 89 states with immediate handback,
  104 with a poll and 104 with either choice. It omits expiry, eviction,
  shutdown and competing sockets. There is no time bound.
* The [native replay](wake.py) inserts [scripted send results](wake.blood)
  into a disposable build of the actual delivery loop. With one byte
  already sent, it checks the same deadline, outstanding offset,
  parking charge and whether the guest is returned exactly once.
  Three builds passed all three event orders. The tests use unconnected
  descriptors and script the watch calls. Real scheduling is tested
  separately on loopback.

| When write space appears | Required action | Controlled change caught |
|---|---|---|
| Before clearing the old report | Retry even after clearing it | Skipping the retry loses the only wake |
| After the second blocked send, before return | Record space while the worker owns the guest and requeue on return | Dropping the report leaves a writable guest parked |
| After return | Ignore new readable data, wake on write space | The ordered replay checks both reports |

TLC also caught the dropped report after a local poll, and a rewind
that emitted the first part twice. The native rewind control fails
earlier, at the saved offset. These are deliberately altered copies.
The [loopback checks](guards.py) passed on all three builds. Both runs
passed the five original slow-reader tests and seven ordered capacity
cases, including equality and one byte over. In the first run 21 of 100
large replies completed on each build. The repeat saw 23, 21 and 20
respectively. The repeat also checked the unread write deadline, clean
drain and cancellation after grace expiry on each adapter.

## Repeat

Linux x86-64, Blood 0.0.19, Go 1.27.5, Lean 4.19 and the pinned TLC
jar. Run from the root with the full history including
[a1b4e4ad](https://github.com/davidfowl/wirelab/tree/a1b4e4ad).
The first prompt attempt stopped before timing because the host lacks
the procfs children list. We used the active benchmark's PPid scan
and restarted all four sizes. The recorded runs used a private
loopback namespace with the caller's UID mapped.

```bash
source env.sh
m=tests.server.slow_replies.wait
python -B -m "$m.report"
python -B -m unittest "$m.test_wait"
python -B -m "$m.cursor"
python -B -m "$m.wake"
TLC_JAR="$PWD/../scratch/tla2tools.jar" python -B -m "$m.model"

out=$(mktemp -d)
bins=()
for policy in ordinary glance park; do
    python -B -m "$m.build" "$out/$policy" "$policy"
    bins+=("$out/$policy/comparison/boundary/blood/store")
done
go build -o "$out/load" bench/scale/main.go
python -B -m "$m.guards" "$out/adapters"
run_local() {
    python tools/netns.py taskset -c 0,1 python -B -m "$@"
}
run_local "$m.guards" "$out/adapters" --stores "${bins[@]}"
for c in paused immediate '3 B' '64 KiB' '1 MiB' '6 MiB'; do
    run_local "$m.run" "$c" "${bins[@]}" --load "$out/load" > "$out/${c// /}.jsonl"
done
run_local "$m.quiet" "${bins[@]}" --load "$out/load" > "$out/quiet.jsonl"
python -B -m "$m.report" "$out"
```
