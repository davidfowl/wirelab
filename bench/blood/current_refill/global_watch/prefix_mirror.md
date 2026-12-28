# Must moving a buffered request update the idle directory?

Local policy for #303 on the [two-poll listener](recheck.md).
Once a request head has started it cannot be retired to make
space. Keep the response order required by RFC 9112 §9.3.2 and
the existing §9.6 handover at a complete response boundary.
After each table operation a rival must see the same vacancy,
ineligible marker or idle timestamp it would see before this
change. No changes to acceptance, deadlines, worker count,
polling, close selection, request parsing or the one-second gate.

A new socket starts with an empty head. Its first sit must
replace zero. Taking that guest out of the table publishes NEVER.
While a worker holds it, the worker may accumulate a prefix.
Putting back that prefix would publish NEVER again. Taking it
back for the next read would also publish NEVER. Omit both
identical writes when and only when the parked head is nonempty.
Keep every publication for empty heads and all vacancy events.
This relies on one owner per seat, serialized table transitions
and a fresh guest with no buffered input on accept. Readers of
the directory observe the stamp alone. They do not depend on a
count or wake from identical writes of NEVER.

## Check the shortcut

[The patch](prefix_mirror.py) applies to the disposable grouped
Blood build at e19c5f8a with the same reservation and second poll.
The [native fixture](test_prefix_mirror.py) calls the generated
`sit`, `stand`, `filled_slot` and publication routines. It checks
the real slot and epoch on initial occupancy, dispatch, 39 prefix
cycles, upload, idle, close, vacancy and reuse. A test-only history
counter recorded 78 writes in those cycles before and zero after.
Both versions had the same directory values. Requiring zero on the
original path fails, as do skipping the initial sit or stand writes.
A first fixture omitted the fill before the vacancy and underflowed
the load count. The corrected fixture uses both real fill transitions.
It substitutes guest records for sockets. These counts describe
the imposed sequence. The number of prefix cycles in HTTP traffic
depends on how bytes arrive and when workers run.

[Lean](PrefixMirror.lean) proves equivalence for one sit and stand
given the ownership premise. Starting a new connection with a
buffered head breaks it. The fixture checks the constructor in
`accept_some` and flags new constructors, direct assignment and
additional mutable seat access in the generated room. An independent
source review found one fresh constructor. Ready, deferred and
stray guests have already left their seats. These text checks do
not track aliases or prove ownership in arbitrary future code.

[TLC](PrefixMirror.tla) explored 132 states at one
local seat, two lifetimes and one fixed rival. [Eight mutations and
four witnesses](test_prefix_mirror_model.py) cover reuse, stale idle
stamps, prefix transitions and publication before the epoch update.
[Vigil](../../../../vigil/models/refill_news.vigil) checked 40 states
and caught two publication mistakes. No build marks were judged.
None of these checks proves a latency bound.

## Socket results

Native check, lint and builds passed. All [12 full](mirror-full.jsonl)
and [eight uneven](mirror-skew.jsonl) cases passed at 512 reuses
each, plus 84 ordered pairs, three EOF checks, 384 interleaved replies
and all [six public and handover gates](mirror-gates.txt). With 65
waiters the longest exchange took 329, 284 and 256 ms for one, two
and four watches at fixed eight workers and 512 slots.

The [single idle return](mirror-first-idle.jsonl) test starts eight
partial heads on the unmarked example. One finishes and becomes
the only eligible idle peer. At one, two and four watches the waiter
finished after 120.947, 123.208 and 121.005 ms. Only the idle peer
was retired and all seven other clients finished their requests.
[The same socket check](quiet_table.md#which-checks-distinguish-the-change)
can pass without a particular wake. It does not count publications.

The [first split order](mirror-split.jsonl.gz) missed three deadlines.
One was untraced. With one watch the first final suffix attempt was
at 1001.284 ms. With four it came at 999.526 ms, followed by 1.122 ms
until waiter verification. Process CPU and peak server RSS are
medians across four launches per row.

| Watches | Passes | Worst wait ms | Server CPU ms | Client CPU ms | Peak KiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 2 | 1011.129 | 45.10 | 57.97 | 2690 |
| 2 | 4 | 997.353 | 55.77 | 50.67 | 2822 |
| 4 | 3 | 1000.647 | 73.41 | 52.63 | 3096 |

## Independent reverse order

A separate archive of be5fedc2 produced the same example digest and
passed the native and Lean fixture tests. The [reverse order](mirror-split-reverse.jsonl.gz)
passed **4/12**. It missed eight deadlines, three without traces.
All five traced misses had their first final attempt after one second
(1004.411–1046.778 ms). In the 1028.159 ms case even the minimum
observed sleep time less head start was 1008.839 ms. Each trace
verified all 328 incumbent replies.

| Watches | Passes | Worst wait ms | Server CPU ms | Client CPU ms | Peak KiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 2 | 1072.109 | 68.04 | 80.76 | 2708 |
| 2 | 1 | 1049.450 | 81.12 | 88.35 | 2830 |
| 4 | 1 | 1028.159 | 88.94 | 73.30 | 3122 |

The longest remaining interval, 57.973 ms, was on one watch.
The client started its final suffix at 1014.136 ms and verified
the announced closing reply at 1068.343 ms. Another client verified
its reply at 1017.041 ms. The waiter finished at 1072.109 ms.
The client clocks do not isolate CPU time or the instant a slot
became available. Preserve this observation alongside the much
shorter tails. The two orders missed 11 of 24 deadlines in total.
Dropping redundant directory writes is insufficient to qualify
this listener. There is no paired speed result here.

## Repeat

Use the [same environment and commands](natural_vacancy.md#repeat).
Replace `natural_vacancy` with `prefix_mirror` in the two build
commands and use the store pin
`d131067e7d53b5707dde13cfa6e393575e7a6df77e938ed5f08f3288f72e1de2`.
Use `--prefix-mirror` with `vacancy_gate` for the example
`4c1cef7f62670e69469965dbc1a05d0474ab86c39b6339e61019d85dae574879`.
Keep each capture in a fresh file. Use the original two CPUs and
the exclusive timing lock. This is an inherited loopback listener
with the [same limits](README.md#what-happens-to-busy-clients).
No shipping changes or active throughput comparison.

```bash
python -B -m unittest "$m.test_prefix_mirror" "$m.test_prefix_mirror_model" "$m.test_split_history"
taskset -c 0,1 python -B -m "$m.first_idle" "$out/first-idle.jsonl" --capture "$out/example" --prefix-mirror
python -B -m "$m.first_idle" "$d/mirror-first-idle.jsonl" --prefix-mirror
python -B -m "$m.vacancy_gate" --prefix-mirror --split "$d/mirror-split.jsonl.gz"
python -B -m "$m.vacancy_gate" --prefix-mirror --reverse --split "$d/mirror-split-reverse.jsonl.gz"
```
