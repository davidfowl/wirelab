# How soon can Blood give the next client a slot?

**Keep this rule experimental.** It saved about 300 ms compared with
[waiting 700 ms](../) when the handover happened immediately and no
client returned. It cost about 300 ms compared with the current rule.
It also lost both requests scheduled to return at 550 ms.

A full listener has eight connections. One hands its slot to a ninth
client that sends only part of a request. Seven peers stay idle. We
time the tenth client from before connect through its checked reply.
In separate runs we ask the oldest idle peer to return at a fixed time
after its first reply. Only a checked response on that socket counts.
No retry can make the test pass.

| Rule | No return, immediate handover | Return at 350 ms | At 400 ms | At 550 ms |
|---|---:|---:|---:|---:|
| Current | 151–160 ms | 0/6 | 0/6 | 0/2 |
| 400 ms after handover, capped | 452–470 ms | 10/10 | 10/10 | 0/2 |
| 700 ms idle | 753–759 ms | 6/6 | 6/6 | 2/2 |

The extra four trials per column at 350 and 400 ms used an ordinary
candidate binary. The 550 ms trial probes the limit of the change.
In all 16 losses the tenth client had finished **before** the returning
client was due to send. In the two candidate losses the margins were
71 and 81 ms. A late wake alone cannot explain those results.
[Raw worker events](trace.jsonl.gz) and [runs without worker logging](silent.jsonl)
retain the target, actual attempt, eventual result and tenth reply separately.

[Following the original sockets](identity/) explains how a later
handover can change the result. With the same 550 ms return target,
delaying client nine by 200 ms changed candidate success from 0/8 to
8/8. Both earlier misses remain part of this experiment.

## Which clock controls retirement?

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
allows asynchronous close. Preserving reuse in these workloads and
serving the second waiter in under a second are local requirements.
There is no signal telling us when an idle client will return.

[The experiment](build.py) keeps the [listener's](../../../../../../src/blood/idle.blood)
one-second threshold while a move is less than 100 ms old. After that,
a move preceding this idle interval leaves the 100 ms baseline alone.
For a move during the interval, use the earlier of 400 ms after the move
and 700 ms after becoming idle. This changes when a worker may first
volunteer. The oldest-peer check, a second selection and the final
nonblocking read still stand between eligibility and closure.

| Pause before client nine | Age at handover of selected idle peer | Idle threshold after recent override | Tenth reply |
|---|---:|---:|---:|
| None | 3.5–4.0 ms | 403.5–404.0 ms | 452–454 ms |
| 200 ms | 202–205 ms | 602–605 ms | 451–453 ms |
| 350 ms | 353–359 ms | 700 ms | 452–508 ms |

Each row uses two traced candidate launches. The measured age selects
the branch. A requested sleep cannot establish that the cap was used.

## What did the proof miss?

[Lean](Gap.lean) checks the guarded arithmetic against the minimum,
bounds it between the two other rules and characterizes exactly when it
permits earlier selection than the 700 ms rule. The [native check](native.py)
compares 45 clock triples with Lean, including one nanosecond on either
side of transitions. Changing `<` to `<=` fails at equality.

Two of six candidate handovers were recorded about 0.09 ms **after**
the client started. The first budget assumed that was impossible.
`Gap.budget` now charges any such delay against the same deadline.
Allow 400 ms after handover, 100 ms for the first poll and 50 ms for
the second. For a fixed move and two successful choices, the handover
delay, excess poll time and remaining reply must total less than
450 ms. The largest charge across those six traces was 16.89 ms.
This conditional arithmetic theorem cannot guarantee CPU time or
progress through repeated handovers.

At `475a26a5`, reviewer `admission_gap_reviewer` independently replayed
the archive and exchanged two peers' idle starts. The thresholds were
correct for the altered clocks. Replay accepted a newer peer being
chosen. [The regression](test_gap.py) now requires the oldest of the
seven observed peers at both choices in all 26 retirement traces.
Filter by handover stamp first, since the departing peer can appear
in earlier samples. This checks consistency of recorded observations.
A clock sample precedes the final read. These logs do not establish
socket identity, simultaneous slot state or the time of the read.
The reviewer did not repeat live traffic.

## What did it cost?

Two opposite launch orders on Linux x86-64 used one switchable
executable and an ordinary candidate build. Each fixed launch checked
40 replies per client across 16 clients. All 10,240 replies passed.
Server CPU is the median of **two** runs per cell. The competing job
shares the client and server CPU. Peak RSS is the maximum across both
loads, in KiB.

| Build and rule | Shared µs/reply | Competing µs/reply | Peak RSS |
|---|---:|---:|---:|
| Switchable current | 204.0 | 132.4 | 2,272 |
| Switchable candidate | 136.2 | 128.8 | 2,276 |
| Switchable 700 ms | 167.9 | 136.3 | 2,276 |
| Ordinary candidate | 158.5 | 120.6 | 2,268 |

The switchable candidate alone ranged from 110 to 163 µs/reply on
the shared CPU. Across all fixed launches p99 admission was 198–324 ms.
[Identical builds varied substantially in earlier runs](../attribution/).
These samples cannot establish a speedup. RSS does not measure allocation.

All [22 ordinary controls](controls.jsonl) passed. Busy and split
schedules each checked 41 replies on each of eight clients plus a
waiter, on shared and separate CPUs. Split waiters took 1,002–1,138 ms.
Those workers already held the next request's first byte, so the
idle deadline does not apply. Keep these waits visible when choosing
a deployment budget. [A separate repeat](merged.jsonl) passed all 22
controls after the parser change in `64cd7ae9`. It uses different
binaries and is excluded from the tables.

## Reproduce

Use `475a26a5` for the original builds based on `56ec516c`, or
`f6de5bab` for the parser repeat. Use the latest replay for the rank
check. The captures used Python 3.12.14, Lean 4.19.0, Blood 0.0.19
and ephemeral loopback ports on CPUs 0 and 1. Network namespaces
were unavailable on this host. Run the groups sequentially.

```sh
source env.sh
p=tests.server.admission.handover.window.gap
python -B -m unittest "$p.test_gap"
python -B -m "$p.replay"

work=$(mktemp -d)
python -B -m "$p.build" "$work"
python -B -m "$p.native" "$work"
# Negative control. Inspect the equality assertion failure.
python -B -m "$p.native" "$work" --mutate
```

The trace and silent groups return 1 on any missed request, including
the baseline controls. Save all launches and check each exit status.
For the parser repeat run only the controls on a fresh build.

```sh
for group in trace silent controls; do
    python -B -m "$p.run" "$work" "$group" > "$work/$group.jsonl"
    echo "$group exit $?"
done
gzip -n -c "$work/trace.jsonl" > "$work/trace.jsonl.gz"
python -B -m "$p.replay" "$work"
```

Replay checks trace assumptions and reports the misses. A successful
replay can describe failed workloads. Before changing the library,
[issue #303](https://github.com/davidfowl/wirelab/issues/303) still
needs a deployment budget, repeated matched costs and evidence tying
choices to original sockets under sustained traffic.
