[Blood admission](../public_refill/) / [Issue #303](https://github.com/davidfowl/wirelab/issues/303)

# Can an earlier refill clock rescue the eighth client?

**Changing only the refill clock cannot recover the four recorded misses if the observation delays stay the same.** We checked this two ways. Lean drops the refill constraint entirely. Native Blood keeps both constraints and removes one deliberate delay at a time. Either delay by itself still produced a late reply in two of four bursts.

## Why the eighth client matters

Eight idle owners fill eight slots. Eight newcomers send a GET each.
[WireLab policy](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
limits the listener to one retirement per scan here. The guarded
[refill experiment](../return_seat/) also checks demand before each
retirement, fills the vacancy and protects a recently active peer.
The local deadline is **under 1,000 ms** from immediately before each
connect through verification of its complete reply. Neither the
deadline nor the eviction policy comes from RFC 9112 §9.5.

The [paired watcher](../../../tests/server/admission/handover/window/first_accept/retire/refill/qualification/wakeup/pair/)
has two clocks. It waits at least 100 ms between first observations
of demand and at least 100 ms from recording a completed refill to
the next decision. A positive observation needs 50 ms of confirmation.
In a burst with demand throughout, the first decision needs 50 ms and
seven more turns need at least 700 ms.

A 35 ms pause before recording each refill can consume another
245 ms. So can a 35 ms pause before each following observation once
its timer has expired and poll has returned. The waits overlap.
Either path alone leaves **5 ms from the first observation** for all
other delays before one second. The deadline starts on the client,
so replay also accounts for the offset between the first observation
and client eight starting its connect.

## Which clock explains the original failures?

Milliseconds from the eighth connect. Each bound stops before the
listener takes its socket for the eighth accept. The scan calculation
uses only the gaps between observations and the final confirmation.
The combined calculation lets refill completion postpone a later scan.

| [Original traces](../public_refill/) | Scan bound | Refill bound | Combined bound | Before accept | Verified |
| --- | ---: | ---: | ---: | ---: | ---: |
| First, 0 ms | 1000.884 | 1010.059 | 1010.601 | 1024.344 | 1025.092 |
| First, 40 ms | 1000.833 | 998.832 | 1002.533 | 1008.830 | 1009.893 |
| Repeat, 0 ms | 1004.198 | 1045.992 | 1049.349 | 1056.730 | 1060.639 |
| Repeat, 40 ms | 1069.237 | 1024.438 | 1072.643 | 1076.531 | 1078.908 |

The second row was ambiguous using the refill bound alone. Its scan
bound already exceeds one second. A quicker client reader cannot
make that accept timely. A different listener could change the gaps.

## What happens with just one delay?

[First](first.jsonl) and [reverse](reverse.jsonl) each contain ten fresh
processes. The offsets add 0 or 40 ms to settling after warmup.
Cells show client eight's verified reply in ms. Bold entries missed
the deadline. Each row is the same guarded candidate. The ordinary
example has no trace code. The four traced examples differ only in
which pauses run. A disabled pause imposes no upper bound on actual
scheduling delay.

| Pause | First 0 | First 40 | Reverse 40 | Reverse 0 | Late / arrivals |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ordinary | 763.560 | 770.817 | 752.877 | 752.773 | 0/32 |
| Traced, neither | 754.053 | 793.635 | 752.915 | 752.570 | 0/32 |
| Before scan | **1049.650** | **1010.599** | 998.051 | 998.659 | 2/32 |
| Before refill stamp | **1016.362** | **1024.758** | 999.756 | 999.383 | 2/32 |
| Both | **1030.703** | **1018.289** | 997.844 | **1000.328** | 3/32 |

All 160 newcomers completed another GET. Six misses were already
late at the pre-accept stamp. The seventh, in reverse with both pauses
at 0 ms, straddled the boundary. The watcher sampled 999.930 ms
before accept and 999.943 ms after. Linux first-byte timestamps
place delivery at 1000.021–1000.024 ms. Client verification ended
at 1000.328 ms. The estimate assumes a stable offset between wall
and monotonic clocks over the sampling brackets.

The [driver](../../../tests/server/admission/handover/window/watch/batch/run.py)
runs the server on CPU 1 and the client on CPU 0. On the four ordinary
runs the largest connect-through-send time was 0.479 ms. Total server
CPU during the bursts was 55.777 ms, client CPU over the full trials
was 100.842 ms, maximum sampled PSS was 1,928 KiB and high-water RSS
was 2,556 KiB. The CPU windows differ. Shared-host order effects and
trace overhead prevent a speed comparison.

## What does Lean check?

For observation N and poll return W, count only the time from the
later of N + 100 ms and W to the following observation. [Clocks.lean](Clocks.lean)
proves in `scanBound` that these gaps plus observation spacing and
final confirmation give a lower bound for any length list, without
refill timing assumptions. The recorded refill interval starts at the
accepted peer stamp and ends at the completion stamp.

For the combined bound start at the first notice and its earliest
confirmation. Apply these steps to the two bounds at each turn.

1. Add the measured refill interval to the decision bound.
2. Take the later of that result and the previous notice bound plus 100 ms. Add the measured scan gap.
3. Take the later of the new notice bound plus 50 ms and the refill bound plus 100 ms.

`bounded` proves the recurrence stays below or equal to the last
pre-accept stamp for any valid list of ordered samples. The
[tests](test_replay.py) include a case with two 60 ms holds. Each
separate bound is 1,170 ms, but a late refill pushes the next
observation out too. The combined bound reaches 1,240 ms.

[Replay](replay.py) checks 20 traces, 140 gaps and 459 poll calculations
including the four historical failures. It checks client identities,
warmup, worker visits, closures, reuse, poll returns, enabled intervals
and both clocks against the earlier and new Lean programs. A 35 ms
interval can include preemption. The proofs assume ordered, nonwrapping
clocks. They do not establish that the source implements the recurrence
or bound future scheduler delays.

## Reproduce

Use a checkout with history through [9eb7bbdd](https://github.com/davidfowl/wirelab/commit/9eb7bbdd).
The build uses that pin for all Blood sources. They were unchanged at
852e6076. Linux x86-64, kernel 6.18.64, Blood 0.0.19 (5e13f0cd),
Clang and LLD 19, Python 3.12.14 with assertions and Lean 4.19.0.

```sh
source env.sh
m=bench.blood.next_turn
python -B -m unittest "$m.test_replay"
python -B -m "$m.replay"   # exits 1 and reports all 11 misses
out=$(mktemp -d)
python -B -m "$m.build" "$out"
python tools/netns.py taskset -c 0,1 python -B -m "$m.capture" "$out" first > "$out/first.jsonl"
python tools/netns.py taskset -c 0,1 python -B -m "$m.capture" "$out" reverse > "$out/reverse.jsonl"
python -B -m "$m.replay" "$out"
```

Run both orders even if the first returns 1. Here network namespaces
were unavailable so we omitted the launcher and used the shared
exclusive loopback lock. Keep new files separate. Replay requires
the archived hashes. All five binaries matched byte for byte across
two fresh builds here. Blood check and lint completed with existing
unused-effect advice. The ordinary and double-pause binaries differ
from the older public refill hashes for reasons still unknown.
Codex reviewer `turn_build` independently reproduced both single-pause
hashes and the new double-pause hash. Reviewer `turn_review` ran the
eight tests at 64529dc4 in a separate archive, replayed the observations
and independently enumerated the paths for all traced turns.

**Decision.** Keep the shipping listener and original deadlines.
Moving just one timestamp leaves the other delay exposed. A candidate
must preserve the owner checks, the [one-waiter controls](../one_waiter/)
and both orders here. The earlier ordinary reuse losses and admission
misses remain on [#303](https://github.com/davidfowl/wirelab/issues/303).
