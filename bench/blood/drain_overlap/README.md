# Who guards the first handoff?

Expected before measurement for [#303](https://github.com/davidfowl/wirelab/issues/303).
In [§674](../drain_refill/) one worker reached its return before
the earlier sender. Only six reports joined and the last client
waited 1,263 ms. The [single-claim rule](../../../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first)
prevents testing two deliberate simultaneous close claims. The same
queued peer can make two polls readable. Keep the single claim, final
read, entire 100 ms drain and 750 ms group limit.

Instead, pause the first returning worker for 35 ms after handing
off the watch and before service. Predict a second worker can start
first on [§665](../drain_events/). Let the watch mark the place of
an ordinary returning owner for up to 100 ms before handing off.
While it is absent, allow an eligible successor to join the existing
FIFO. Expect it to wait through publication and the first drain.
The marker authorizes no close. Recheck demand at each reply.

Keep the unmodified independent writers, both phases and orders,
ordinary and timestamped builds, serial sends, and single-waiter
and reuse controls. Require every returning owner to get a complete
response, [announced close](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
and EOF. Every queued client must get its verified response under
one second from connect and a second successful GET. Retain the
strict owner time bound too. These are local targets. The experiment
changes only disposable Blood listeners.

## A reproducible improvement with a narrow scope

After the first ordinary dispatch, the watcher used to wait for a
visible drain before it would protect the next returning owner.
That was too late. Pausing the first worker after handing off the
watch let the next worker run **23.33–23.86 ms earlier**. The first
owner got a normal reply, then the listener retired that connection
to admit the last arrival. With the marker, the second worker ran
**100.48–100.92 ms later**. Two or three reports joined during the
35 ms pause. All seven successors waited their turn. These are
worker entry times from [forward](events.jsonl) and independent
[reverse](backwards.jsonl) runs, relative to the first owner's entry.

Four bursts per row. Each includes 32 returning owners and 32 new
arrivals across both orders. Times are maxima in ms. The last
column measures how late the client started its scheduled send.
Only the traced builds record whether the pause ran.

| Watch | Intervention | Trace | Announced | New reuse | Late arrivals | Arrival | Owner | Send lag |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| §665 | First worker | Yes | 28 | 32 | 4 | 1325.69 | 585.97 | 2.76 |
| Marker | First worker | Yes | 32 | 32 | 0 | 951.39 | 668.16 | 0.54 |
| §665 | First worker | No | 28 | 32 | 4 | 1348.27 | 547.82 | 5.80 |
| Marker | First worker | No | 32 | 32 | 0 | 958.05 | 672.90 | 1.93 |
| §665 | None | Yes | 32 | 32 | 0 | 924.59 | 631.53 | 1.88 |
| Marker | None | Yes | 32 | 32 | 0 | 925.75 | 657.66 | 1.66 |
| §665 | None | No | 32 | 32 | 1 | 1092.09 | 722.35 | 4.52 |
| Marker | None | No | 30 | 31 | 3 | 1483.40 | 756.19 | 39.09 |

With tracing and no hold, median server/client CPU was 43.85/61.11 ms
for §665 and 47.94/61.65 ms with the marker. Median PSS before/after
was 1879/2053.5 and 1871.5/2059.5 KiB. With the hold the corresponding
CPU measurements were 23.21/23.48 and 36.02/40.49 ms, PSS 1874.5/2060
and 1864/2068 KiB. These are diagnostic process costs per burst.
More successful announcements also changed the work. A shorter
maximum arrival in a controlled pause does not establish a speedup.

## Why it still fails

**Keep the shipping listener.** In the ordinary forward 15 ms phase
two owners missed announcements, newcomer one lost reuse and three
arrivals finished late. Maximum client launch lag was 39.09 ms.
The last owner spent about 62 ms between starting and finishing its
send. A [different serial case](reverse.jsonl) paced by earlier
replies started the last return 532.70 ms late. That owner saw a
reply without an announcement, newcomer one lost reuse and newcomer
eight took 1,271.86 ms. We lack worker clocks in these runs.

Three [forward matrix](matrix.jsonl) cases missed the limit. With a
20 ms phase and two returns, the last six arrivals were late and
the maximum was 2,014.81 ms. At 70 ms with one and two returns the
maxima were 1,047.01 and 1,114.11 ms. The five ordinary controls,
two gap checks and two paused cases passed.

The [reverse matrix](back.jsonl) passed the client checks in all 18
cases. **One failed the existing timestamp audit.** At 70 ms with
three returns, the estimated upper bound on arrival eight's first
byte exceeded the peek by 88,730 ns. The conversion brackets a
realtime timestamp with monotonic samples. The lower estimate still
preceded the peek. Keep the failed audit and original bounds without
inferring a late reply from that upper estimate.

## What the watch can guarantee

[Build](build.py) marks a full, occupied listener's ordinary returning
owner before handing off the watch. Require an empty head, no upload,
at least 100 ms of service and an observed queued peer. Clip the
marker to the owner's original deadline. A later eligible report
from a different place can join while the marked seat is absent.
A returning worker can publish a closing seat between two reads.
Check the seat before consulting the claim, on both join and grant.
The existing eligibility checks at reply time still decide closure.

[Lean](Lead.lean) proves clipping, addition safety and the observation
order under the stated interval assumptions. [Native replay](bridge.py)
compiled the installed deadline helper. All 20 cases matched. Keeping
stale deadlines differed on six, dropping the cap on three. Source
order checks are syntactic. [TLC](model/) checks 346 states including
the delay and ordinary publication. Codex `blood_progress` supplied
the model. Codex `root` reproduced it and the seven controls and
witnesses, including a stale claim read in the first draft.

The worker can still be absent at expiry. Reports collected together
by welcome can both escape before the first pop installs its marker.
The model assumes distinct turns. Even on distinct turns, held FIFO
uses join order. In the reverse marked trace at 15 ms, owner six
finished sending before five but joined after five. Test a controlled
same-batch handoff next. The unlogged misses cannot identify the cause.

## Repeat and reproduce

Once compilation finished, the [isolated ordinary repeat](repeat/ordinary.jsonl)
lost one announcement and one reuse in **both** marked bursts.
Maximum arrival was 1,406.80 and 1,327.65 ms with at most 1.05 ms
client launch lag. Both unmarked controls passed. The serial repeat
missed at 1,033.80 ms on the marker with the fifth return shifted
by 15 ms, despite all announcements and reuses. The repeated matrix
passed all 18 cases. Retain the earlier misses separately.

Blood 0.0.19 on Linux x86-64. Six [new builds](hashes) passed check,
lint with advice, and native compilation. Reused the pinned §665
fence and trace binaries and earlier rearm. Codex `blood_progress`
ran backwards, reverse and back independently from a separate archive
of 7898bf77 on the same host and binaries. The first forward captures
overlapped unrelated compilation on other CPUs. Independent writers
used CPU 0 and the listener CPU 1. Network namespaces were denied.
We omitted the namespace launcher and serialized the captures with
the shared timing lock. No sustained load or production comparison.

```bash
source env.sh
export TMPDIR=$(mktemp -d)
export TLC_JAR=/path/to/tla2tools.jar
u=bench.blood.drain_overlap
python -B -m "$u.bridge"
python -B -m "$u.model.model"
python -B -m bench.blood.drain_events.model.model
python -B -m unittest "$u.test_overlap" bench.blood.drain_refill.test_refill bench.blood.drain_events.test_events bench.blood.drain_budget.test_budget bench.blood.drain_dispatch.test_dispatch
python -B -m "$u.replay"
```

Replay returns 1 with 19 original and five repeat failures including
the rearm controls and the timestamp audit. [Tests](test_overlap.py)
challenge wrong generations, altered expiry, lost markers and missing
or short pauses. For fresh measurements save stdout and status from
each invocation, with the last three in a separate repeat directory.

```bash
bin=$(mktemp -d)
python -B -m bench.blood.drain_dispatch.build "$bin"
python -B -m bench.blood.drain_events.build "$bin" fence fence_trace
python -B -m "$u.build" "$bin"
for mode in events first controls matrix gap paused backwards reverse back ordinary reverse matrix; do
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -m "$u.capture" "$bin" "$mode"
done
```

At dab1652f, independent review reproduced the 24 failures but could
alter a grant clock or add a second error to the receipt failure
without changing replay. Check the original failed row's digest and
all 56 marked grants against the preceding owner's drain clock.
The sample is earlier than drain completion. Require ordered join
timestamps. These are checks on these captures. A different grant
path or a new clock discrepancy requires separate review.
