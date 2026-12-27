[Blood admission](../reuse_clock/) / [Issue #303](https://github.com/davidfowl/wirelab/issues/303)

# How many owners need to give up their places?

**Four can be enough. Three cannot meet the traced schedule.** Eight clients
were waiting to connect. When four current owners returned for a final
reply, changing when the listener next checked for room brought the last
client under one second in all four runs. With three returns the listener
still needed five separate decisions. Even perfect wakeups came too late.

These are experiments on [guarded refill](../return_seat/) built from
9eb7bbdd. **Keep the shipping listener unchanged.** The revised timer
still missed 16 deadlines and used more CPU in this sample. The
[earlier reuse losses](../reuse_clock/) also remain open.

## One burst

Eight owners occupy eight places. After 20 or 70 ms they each complete
another GET, with a 10 ms lead for the first. Eight newcomers connect
and send GETs. Starting 120 ms after that first refresh reply, one
owner returns every 12 ms until the chosen count is reached. Each
expects a final 200 with an announced close and EOF. The other owners
stay idle. Every newcomer must receive a complete verified response in
**under 1,000 ms from its own connect attempt** and then reuse the socket.

Here is the eighth client's time in ms, both launch orders rounded to
the nearest ms. The phase changes where the refresh falls in the
listener's scan cycle. The first column includes the case where nobody
returns and the extra protection never starts.

| Timer and phase | 0 | 1 | 3 | 4 | 5 | 8 |
|---|---:|---:|---:|---:|---:|---:|
| Regular 20 | 921 / 921 | 1321 / 1325 | 1121 / 1121 | 1021 / 1020 | 921 / 920 | 194 / 191 |
| Recheck 20 | 934 / 921 | 1262 / 1251 | 1051 / 1051 | 951 / 950 | 849 / 854 | 193 / 194 |
| Regular 70 | 871 / 870 | 1272 / 1274 | 1071 / 1071 | 969 / 962 | 872 / 872 | 194 / 193 |
| Recheck 70 | 862 / 887 | 1224 / 1266 | 1052 / 1055 | 953 / 943 | 849 / 851 | 194 / 191 |

The [regular orders](first.jsonl) and [their reverse](reverse.jsonl)
missed 22 of 192 replies. The [revised timer](ordered.jsonl) and
[reverse](ordered-reverse.jsonl) missed 16 of 192. Each pair saw
84 announced closes and 192 successful second GETs. Median server and
client process CPU per burst rose from 4.46 and 3.94 ms to 5.51 and
4.88 ms. Median server PSS before and after went from 1,895 / 1,907
to 1,899 / 1,941 KiB. CPU covers connects through the last original
return or newcomer reply, excluding setup and reuse. These short runs
were consecutive on a shared host. Repeat with interleaved controls
before attributing a cost difference to the timer.

## Why the cutoff changes

The [local retirement rule](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
allows one retirement per scan at eight places. The guarded experiment
also protects a previously idle owner after a handover. Let S be the
oldest remaining owner's idle stamp, M the recorded last move, and k the
number of announced departures. For 1 through 7 returns, S ≤ M, no
further voluntary departures and an unchanged move stamp, the earliest
possible last decision in this schedule is bounded below by

    max(S + 600 ms, M + 400 ms) + 50 ms + (7 − k) × 100 ms

The first two terms protect reuse and confirm demand. Each additional
decision costs at least another 100 ms. [Lean](Queue.lean) proves the
bound for natural nanosecond clocks with these hypotheses. For one to
three returns, if S is at or after refresh began and every connect starts
within 50 ms of refresh, at least one deadline must be missed even
before accept. For four, S must precede the latest connect plus 50 ms
and M must precede it plus 250 ms. Neither condition guarantees success.

In two separate instrumented runs with four returns the lower bounds
were 948.7 and 948.6 ms. Actual final decisions took 1,019.5 and
1,029.7 ms. The [forward](trace.jsonl) and independently rebuilt
[reverse](trace-reverse.jsonl) diagnostics had 14 late clients. All
14 were already late **before** the server entered accept. Timing
this instrumented binary cannot attribute a particular ordinary miss.

[Replay](replay.py) matches accepts and first worker visits by slot
and birth stamp. It checks the selected idle owner, departure counter,
notice, confirmation, retirement and replacement. It feeds each partial
trace to Lean and compares its bound with the last decision. All eight
partial traces met the assumptions. The uninstrumented orders are
measurements only. In particular, in the revised 70 ms phase with one
return, the last connect started 58.15 ms after refresh began. Its miss
counts in the table and falls outside the 50 ms premise.

The proof assumes the schedule. It does not verify the Blood compiler, clock
sampling or general listener progress. Client observations use Linux
SO_TIMESTAMPNS for the first byte, assuming stable wall-to-monotonic
offsets within the sample brackets, and a separate complete-reply stamp.

The [recheck](build.py) schedules an earlier scan only for a full table,
a protected idle owner, no live claim and no pending notice. It still
rechecks demand, ownership and readiness. The [first version](early.jsonl)
and [reverse](early-reverse.jsonl) also missed 16 of 192, with median
server CPU 6.94 ms. An [independent repeat](review.jsonl) passed with
four and missed with three. The revised version guards the age calculation
when an owner publishes a stamp newer than the listener's clock sample.

**Next decision for #303.** With one return, seven retirements must fit.
After a 600 ms wait and 50 ms confirmation, six intervals share roughly
350 ms. A different cadence after confirmed pressure would need a fresh
proof of the single-waiter limit, reuse checks and the original timing
controls. More precise wakeups alone cannot close this issue.

## Repeat

Linux x86-64, CPUs 0 and 1, Python 3.12.14, Lean 4.19.0, Blood 0.0.19
(5e13f0cd), Clang and LLD 19. Use a checkout with history. The build
uses disposable copies and runs Blood check, lint and build. Lint
reported unused effects. The archived replay exits 1 with 33 failed
bursts across all arms including diagnostics and the separate repeat.

```sh
source env.sh
m=bench.blood.announced_turn
python -B -m unittest "$m.test_replay"
python -B -m "$m.replay"
out=$(mktemp -d)
python -B -m "$m.build" "$out/bin"
for order in first reverse trace trace-reverse early early-reverse review ordered ordered-reverse; do
  python tools/netns.py taskset -c 0,1 python -B -m "$m.capture" "$out/bin" "$order" > "$out/$order.jsonl" || echo "Check $order"
done
python -B -m "$m.replay" "$out"
```

Here the host denied namespaces. We serialized loopback runs with the
shared lock instead. The listener used CPU 1 and the client CPU 0.
Keep all output on failure. Replay checks the archived schedule and
binary identities. Different schedules may fall outside those premises.
