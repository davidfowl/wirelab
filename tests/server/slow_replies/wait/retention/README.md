# Does Blood still owe clients 116 MiB of replies?

**The listener had no outstanding reply charge after any wave.**
The [earlier observation](../) was process memory. We can reproduce
it and change it dramatically by tuning glibc alone. Neither setting
we tried earned a change to the server.

## Follow one reply

The [store](https://github.com/davidfowl/wirelab/blob/a1b4e4ad/comparison/boundary/blood/main.blood#L47-L81)
keeps the value from a PUT. Each GET copies it into a response.
When the socket fills, a worker can [reserve space](https://github.com/davidfowl/wirelab/blob/a1b4e4ad/src/blood/room.blood#L542-L561)
and leave the response with the listener. A worker that picks it up
[returns the charge](https://github.com/davidfowl/wirelab/blob/a1b4e4ad/src/blood/application.blood#L530-L540)
**before** trying to send the rest. A second wait needs another
reservation. Even a perfectly balanced counter says nothing about
the bytes held by a worker during a send.

[Disposable instrumentation](trace.py) records the slot and request
ordinal, whether the response ever waited without a worker, whether
the worker just before the handler differed from the one completing
the send, a snapshot of the listener charge and the counts of waits
and returns. Worker identity is compared locally. A change and a
return to the first worker would be invisible. We did not observe
the allocator's free calls.

| [Traced GETs](ownership.jsonl.gz) | Completed | Parked at least once | Different final worker | Reservations returned | Quiet PSS after wave two |
|---|---:|---:|---:|---:|---:|
| Ordinary wait | 3,000 | 0 | 0 | 0 | 56.38 MiB |
| Wait at most 1 ms per poll | 3,000 | 864 | 785 | 899 | 101.40 MiB |
| Park immediately after retry | 3,000 | 2,043 | 1,849 | 2,215 | 116.20 MiB |

We ran all six orderings, with two waves per process. We checked
all 250 responses per wave including warmup. Every slot had consecutive
ordinals, every reservation had a matching return and no reply parked
more than twice. After the four clients exited, we waited a second,
sampled PSS, then sent a fresh GET for an absent key. The diagnostic
read the listener charge before serving that 404. All 36 reads were zero.
These probes and the logging can affect scheduling. We compare allocator
settings separately on binaries without either change.

## Would the check notice a mistake?

**Counting calls alone missed it.** A [fourth build](short.jsonl.gz)
subtracted one byte too little each time it resumed a 6 MiB reply.
The load generator verified all 500 responses and all 363 calls to
return the charge still matched reservations. The counter showed
182 bytes after the first wave and 363 after the second. The normal
replay rejects this trace.

[Lean](Ledger.lean) proves that for every finite interleaving of
reservations and exact returns the counter equals the sum of pending
charges. Returning any one entry works, regardless of worker or
order. Four non-pipelined peers at one charge each of at most
6 MiB plus 81 bytes cannot reach the 128 MiB eviction threshold.
When the list empties the counter is zero.

The proof assumes sequentially consistent operations and one exact
subtraction for an entry still on the list. It covers the successful
path here. It does not prove the Blood executable follows that model.
The [replay](report.py) checks each completion snapshot is an integral
number of these charges, at most three because one peer just completed.
It cannot see every intermediate state, establish liveness, or cover
eviction, cancellation, teardown and concurrent unrelated traffic.

## What happens when we change only malloc settings?

Each row below is the median of eight fresh launches. Within each
workload we rotate the order, repeating the default on the same binary
as a noise control. Each launch has one PUT and two waves of GETs.
PSS includes the stored value. We read it one second after each client
process exits. CPU is server process time per checked GET, p99 is
client latency including byte checks, and rate is client wall throughput.
All timing columns use wave two. Client and server share CPUs 0 and 1.

| [6 MiB ordinary](ordinary.jsonl.gz) | Wave 1 MiB | Wave 2 MiB | CPU ms/GET | p99 ms | GET/s |
|---|---:|---:|---:|---:|---:|
| Default | 56.37 | 56.37 | 2.54 | 25.83 | 372 |
| Repeat | 56.32 | 56.32 | 2.59 | 28.91 | 372 |
| One arena | 14.37 | 8.44 | 3.54 | 33.31 | 295 |
| Fixed threshold | 8.38 | 8.38 | 5.42 | 48.00 | 196 |

| [6 MiB immediate park](park.jsonl.gz) | Wave 1 MiB | Wave 2 MiB | CPU ms/GET | p99 ms | GET/s |
|---|---:|---:|---:|---:|---:|
| Default | 107.20 | 122.33 | 2.66 | 30.46 | 358 |
| Repeat | 116.32 | 119.27 | 2.73 | 45.74 | 341 |
| One arena | 8.32 | 11.31 | 3.41 | 30.41 | 289 |
| Fixed threshold | 8.36 | 8.37 | 5.16 | 37.18 | 212 |

For both builds, both settings reduced PSS below both controls in
all eight rounds after each wave. One arena cost more CPU than both
controls in seven of eight second waves per build. Its ordinary PSS
after wave two ranged from 8.43 to 38.22 MiB. The fixed threshold
cost more CPU and delivered fewer GET/s in every pair. The two default
launches alone differ by 15 ms in median p99 with immediate parking.

| [3 B ordinary](small.jsonl.gz) | Wave 1 MiB | Wave 2 MiB | CPU µs/GET | p99 ms | GET/s |
|---|---:|---:|---:|---:|---:|
| Default | 2.146 | 2.146 | 9.35 | 0.210 | 75,714 |
| Repeat | 2.146 | 2.146 | 9.73 | 0.217 | 73,330 |
| One arena | 2.113 | 2.116 | 10.08 | 0.230 | 71,724 |
| Fixed threshold | 2.146 | 2.146 | 10.17 | 0.231 | 71,202 |

Across 2,560,000 timed small GETs, the one-arena memory saving was
about 30 KiB after wave two. Its CPU was lower than both controls in
three rounds and higher in three. The fixed threshold gave no clear
memory benefit here. The next useful experiment is [avoiding the
large copy](https://github.com/davidfowl/wirelab/issues/297) while
keeping each in-flight version alive.

## Repeat

Linux x86-64, glibc 2.41, Blood 0.0.19, Go 1.27.5 and Lean 4.19.
Use the full history for the pinned [source](https://github.com/davidfowl/wirelab/tree/a1b4e4ad).
The server has eight workers and 512 places. The [Go client](../../../../../bench/scale/main.go)
uses four connections and four senders. Each wave warms up with 50 GETs
and measures 200 for large bodies, or 20,000 and 40,000 for small ones.
The CPU window starts after warmup, just before signalling the client,
and ends when its result line arrives. The process clock includes
all server threads. The client records replacement connections separately.

The server child starts without inherited `MALLOC_*` or `GLIBC_TUNABLES`.
One arena sets `MALLOC_ARENA_MAX=1`. Fixed threshold sets
`MALLOC_MMAP_THRESHOLD_=131072`. These are independent launch settings.
They affect glibc allocation and release decisions throughout the process.
The data do not identify which allocation, arena or individual thread
kept each page. A single second of quiet also cannot predict steady
memory under a sustained workload.

Replay the archives from the repository root.

```bash
source env.sh
m=tests.server.slow_replies.wait.retention
python -B -m "$m.report"
python -B -m unittest "$m.test_retention"
lean -DwarningAsError=true tests/server/slow_replies/wait/retention/Ledger.lean
```

For a fresh run use the ordinary and park binaries and load generator from
the [parent build](../#repeat). Keep the same `out` directory. Run the
commands serially on one host. We used a private network namespace with
the caller's UID mapped. On hosts with permission to create a network
namespace directly, the project launcher suffices.

```bash
for policy in ordinary glance park; do
    python -B -m "$m.trace" "$out/traced-$policy" "$policy"
done
python -B -m "$m.trace" "$out/traced-park-short" park --short-return
for policy in ordinary park; do
    run_local "$m.run" "$policy" "$out/$policy/comparison/boundary/blood/store" \
        "$out/load" '6 MiB' > "$out/$policy.jsonl"
done
run_local "$m.ownership" "$out" > "$out/ownership.jsonl"
run_local "$m.ownership" "$out" --short-return > "$out/short.jsonl"
run_local "$m.run" ordinary "$out/ordinary/comparison/boundary/blood/store" \
    "$out/load" '3 B' > "$out/small.jsonl"
python -B -m "$m.report" "$out"
```
