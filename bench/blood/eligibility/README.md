# When can the oldest idle client first make room?

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
permits an idle close. [WireLab policy](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
and [#303](https://github.com/davidfowl/wirelab/issues/303) are stricter.
Preserve the idle protection, the two demand checks at least 50 ms
apart, the last readiness check and the oldest eligible choice.
Verify a complete new response within one second and another GET
on every connection that should have survived.

The [paired timer](../../../tests/server/admission/handover/window/first_accept/retire/refill/qualification/wakeup/pair/)
can shorten the gap after a successful replacement. What about
the **first** replacement? If a full watcher checks when the oldest
client has been idle for 90 ms, a 100 ms retry adds 90 ms beyond
the age threshold. Try waking in 10 ms to check again. This
timer gives no permission to close a connection.

Compare both orders with recent and settled owners, one and eight
arrivals and a returning owner. Keep the one-second deadline, every
miss and the client and server costs separately. A recent idle owner
can be about to write. Reject the change on lost reuse or extra
displacements, even if a queued GET arrives sooner.

## Decision

Reject this change. One new request got a full reply in 457 ms and the
returning owner got the promised reply announcing close. Yet the listener
lost **two** owners, leaving seven usable connections out of eight
([repeat](current/repeat.jsonl), row 23). A test that just checked the
two responses and their latency would have passed. In row 15 only four
newcomers passed the keep-alive check. The fifth reply announced close.
The run stopped there. We have no timings for completions five to eight
or count of surviving owners in that row.

Both are disposable variants, including the paired control. These
observations disqualify the trial. They cannot attribute the extra
close to the change or establish how the shipping listener behaves.
The next useful measurement is to identify when the returning worker
claims and releases its seat, when the watch sees that progress and
which seat it retires. A client send cannot establish a server read.

This is a deliberate difference from [nginx's bounded batch
drain](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c#L1405-L1442).
Reuse the oldest-first idea. Check how many connections survived even
when the queue cleared. See the [source and test comparison](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
for the scope of the pinned tests. No nginx execution here. Neither
the exact count nor the one-second target comes from RFC 9112.

## What the timer buys

The [build](build.py) changes a disposable copy of Blood's
[room](../../../src/blood/room.blood). At the first scan, find the
oldest idle guest with no upload or close pending. If even that guest
is too young, none can pass the age test. The paired watcher also
checks move protection on the oldest candidate after selection. Keep
that protection. With no outstanding notice or live claim, use the
first permitted look if it falls inside the next 100 ms. Every other
path keeps its previous timer. Recheck the table on wake and before
retirement. No per-connection storage is added.

On Linux, fill eight places, wait 20 or 70 ms, refresh all eight
owners with another GET and give the first a 10 ms head start.
Queue one or eight new GETs. In a third case send one and have the
oldest owner return 120 ms after its previous reply. Check its
announced close first. Verify the new replies, wait 300 ms and issue a
GET on each surviving connection. Repeat both orders in a second
checkout using the same native executables.

The table uses [1fa39ac0](https://github.com/davidfowl/wirelab/commit/1fa39ac0)
after the shared reply change. Entries are medians per matched burst,
paired timer → earlier timer. Worst time is from before each connect
to verification of its full reply, taking the maximum for that burst.
Include late replies and the extra displacement. The aborted burst
has no full duration and is reported separately above.

| New GETs | Earlier in | Worst ms | Server CPU ms | Client CPU ms | Final PSS KiB |
|---|---:|---:|---:|---:|---:|
| 1 | 6/8 | 184 → 128 | 0.92 → 1.12 | 0.45 → 0.62 | 1922 → 1929 |
| 8 | 7/7 completed pairs | 909 → 843 | 8.34 → 10.39 | 5.12 → 7.13 | 1924 → 1940 |
| 1 with return | 2/8 | 204 → 208 | 1.42 → 1.79 | 1.94 → 1.47 | 1906 → 1918 |

The [first order and its reversal](current/recent.jsonl) passed.
In the [independent repeat](current/repeat.jsonl) the paired timer
also missed with an eighth reply at 1023.588 ms after its connect
began. All sends finished within 0.452 ms of burst start. No accept times there.
CPU covers both processes separately from the start of the burst
through verification. PSS is sampled after settling, before the last
reuse checks. Neither allocations nor peak memory were measured.
Shared host scheduling varied. These small bursts cannot establish
a CPU regression or a throughput win.

At [5da678dc](https://github.com/davidfowl/wirelab/commit/5da678dc),
one and eight improved in 7/8 and 6/8 pairs (189 → 138 and 886 → 841 ms).
Returns improved in 2/7. In [recent](recent.jsonl) rows 23 and 24
the new request was sent 539 and 94 ms past the owner's target,
invalidating one pair. In [repeat](repeat.jsonl) row 21 all eight
sends finished within 0.671 ms. Verification of the sixth reply followed
the fifth by 443 ms. The last three took 1057, 1057 and 1159 ms.
The capture lacks accept and kernel data. Its cause remains unknown.

At **each** revision the unchanged qualification schedules passed
in both orders (16 + 16), including the 512-place cases, split input
and shifted return. The 26 reuse and cost controls passed too.
The extra schedules above found what those checks missed.

## Separate the clocks

These are new executions at 5da678dc. Instrumentation changes timing.
[Receipt](receipt.jsonl) holds the reader just before reply six in
a 70 ms, eight-client burst. Match accept ports to connections, then
match workers by seat and accepted timestamp. Linux SO_TIMESTAMPNS
on a one-byte peek estimates when the packet carrying the start of
the response reached the client. Convert realtime to monotonic with
offset samples around the peek, assuming a stable clock over the
interval. This cannot time the final byte.

| Requested reader pause ms | Worst packet upper estimate ms | Worst verified ms |
|---:|---:|---:|
| 0 | 840.898 | 841.332 |
| 443 | 847.955 | 989.871 |
| 550 | 841.457 | 1090.856 |
| 0 | 838.026 | 846.037 |

A 443 ms pause alone did **not** reproduce the miss. A 550 ms pause
made three verifications late. Keep them late. Conversely, in the
[paired delay control](delay.jsonl) the server pauses 35 ms twice
between turns with settled owners. Successful accept of the eighth
connection was already late at 1010.332 and 1008.081 ms. Client read
order cannot explain those misses.

In [12 traces](trace.jsonl), 23 of 35 timer choices shortened the
retry. Ten traces had a shortened retry between burst start and first
notice. Four returning owners sent during the 50 ms grace window.
The ordinary traces record peer ports but lack a client port map.
Their correspondence uses connection and acceptance order. Only the
receipt and delay samples check the mapping. The [replay](replay.py)
compares 46 native timer decisions, 70 paired looks and 285 poll
samples to Lean across the three traced schedules. [The model](MODEL.md)
covers one retirement and cannot rule out two displacements across
turns. The native helper matched 57 boundary cases. Dropping move
protection changed two and dropping scan spacing changed six. These
mutations exercise the helper alone.

## Reproduce

Use Linux x86-64, Blood 0.0.19 (5e13f0cd), Python 3.12.14, Lean 4.19
and the pinned TLC jar. The first build attempt reused one Blood
database across directories and failed on a stale source path. Use
a fresh database for each binary. We matched the regenerated Blood
sources to all six build trees. Namespaces were unavailable here.
Use exclusive loopback runs and serialize timings. Run from the root.

```sh
source env.sh
m=bench.blood.eligibility
python -B -m "$m.decision"
python -B -m "$m.model"  # set TLC_JAR
python -B -m unittest "$m.test_replay"
python -B -m "$m.replay"  # expected exit 1, six original and three current failures

d=$(mktemp -d)
python -B -m "$m.build" "$d/original" original pair age age_trace age_delay_trace
python -B -m "$m.build" "$d/current" current pair age
for rev in original current; do
  for mode in first reverse controls recent repeat; do
    taskset -c 0,1 python -B -m "$m.capture" "$d/$rev" "${mode/repeat/recent}" > "$d/$rev/$mode.jsonl" || echo "$rev $mode failed"
  done
done
for mode in trace delay; do
  taskset -c 0,1 python -B -m "$m.capture" "$d/original" "$mode" > "$d/original/$mode.jsonl" || echo "$mode failed"
done
taskset -c 0,1 python -B -m "$m.receipt" "$d/original" > "$d/original/receipt.jsonl"
```

Review fresh captures separately. The replay checks the archived
binary digests, schedules and prefix of the interrupted trial.
An independent reviewer ran both reverse qualifications and both
recent repeats. Their altered traces exposed missing checks for
early replacement, duplicate timers and worker order. The replay
now rejects those alterations. In a separate checkout of 8d1a280a
the reviewer matched all 13 captures byte for byte, passed the ten
tests and reproduced the nine failed rows. There was no sustained run.
