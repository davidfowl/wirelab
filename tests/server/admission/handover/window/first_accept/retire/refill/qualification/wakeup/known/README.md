# What if the queue observation fails?

Keep the ordinary timer after a failed observation. Only an explicit
empty queue, with a known eligible owner and no pending confirmation,
can justify listening for an earlier event. A positive result can
trigger the original demand checks. No observation lets an event
retire a peer directly. Test the decision with a synthetic unknown
outcome and the native listener with the same admission and reuse
checks. Keep the first experiment separate.

## How strict is the target?

Before the comparison, require the same eight available places, eight
settled owners and 0, 1 or 8 new clients. Test shipping Blood, revised
wake and pinned nginx, then reverse the order. One second per new
client from connect through complete verification, no retries. Check
the exact displaced owners and another GET on every survivor and
newcomer. Expect the timer to cost Blood time and check whether the
extra protection buys reuse. These are local targets. Count a timeout,
an idle close and a missing reply separately.

Also check active clients with the earlier 16-client comparison
driver. A burst cannot tell whether a client that returns during
retirement gets a reply. Keep both first success including retries
and all the attempts that received no bytes. Report partial replies,
pending requests, noticed closes, client dispatch and server costs.

**Keep the deadline and separate the outcomes.** A client with no
reply, an idle client noticing EOF before writing, and a client that
gets a complete reply after one second face different costs. A retry
can hide the first. A broad "silent close" count can confuse the first
two. [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
permits idle closure. The no-surprise reuse target and the one-second
limit are WireLab policy. Neither comparison establishes a protocol
violation or a general safety ranking.

### All eight owners idle

[Both orders](compare.jsonl) used [the same client](compare.py).
Times in ms are the slowest new reply in each process. The last two
columns cover just the eight-arrival burst. Server CPU stops at the
last verified reply. The client sends all eight before collecting
any replies, so the final send can affect even the first observation.

| Listener | One arrival | Eight arrivals | Final send | Server CPU |
| --- | ---: | ---: | ---: | ---: |
| Shipping Blood | 151.079 / 52.048 | 1,107.500 / 1,209.706 | 0.944 / 0.737 | 9.722 / 21.595 |
| Revised wake | 51.226 / 51.524 | 755.514 / 770.639 | 0.638 / 0.425 | 7.306 / 5.993 |
| nginx | 0.612 / 1.080 | 2.253 / 4.561 | 0.713 / 4.395 | 0.405 / 0.420 |

Shipping missed client 8, then clients 7 and 8. Every listener
displaced exactly the expected owners, including zero with no arrival.
All 144 successor GETs succeeded. Settled PSS after eight arrivals
was 1,898–1,918 KiB for shipping, 1,894–1,910 for wake and 1,182
for nginx. Zero arrivals tests survival only. No idle CPU inference.

An early wake still leaves Blood spending at least 750 ms on eight
confirmations and the gaps between them. That protects a client
about to return. The idle test alone shows no benefit from this cost.
nginx can [drain reusable connections under pressure](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c#L1405-L1445).
We observed [four warnings](compare.stderr) about reusing connections.
See the [earlier comparison](../../../../../../../comparison/) for the
pinned keepalive shutdown test and the limits of that analogy.

### Clients that come back

[Six five-second runs](returns.jsonl) used [the same 16-client driver](returns.py)
with a 30 ms pause, occasional longer pauses and 10 ms of simulated
travel each way. Clients retry on fresh sockets. All 16 reached a
first success in each run. Times include retries. The counts include
every attempt, including ones followed by success.

| Listener | Complete GETs | Empty reuse | Empty fresh | Last first success, ms | Server µs per success | Midpoint PSS, MiB | Worst dispatch p99, ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Shipping Blood | 1,481 | 0/1,120 | 0/362 | 561.65 | 519.6 | 1.95 | 21.77 |
| Revised wake | 1,442 | 0/1,111 | 0/332 | 586.15 | 491.8 | 1.94 | 50.44 |
| nginx | 2,197 | 61/81 | 150/2,327 | 74.66 | 153.9 | 1.15 | 19.03 |

nginx completed the most GETs and clients noticed 2,087 closes
before another attempt. Blood announced closure on 335 and 305
replies respectively. Each Blood build had one fresh request still
pending at the observation cutoff. No partial reply or refused
connection occurred. The longest successful fresh attempt on wake
took 1,253.06 ms in round one. A first success within budget says
nothing about a later admission. The driver records the distribution
of successful attempts and has no per-attempt one-second cutoff.

Empty means no response byte observed. A write can fail locally.
Neither receipt of a GET at the server nor a lost operation follows
from this count. Closed-loop clients generate different numbers of
attempts and reuse opportunities. Do not extrapolate these ratios
to default limits. CPU per success for wake was higher in round one
and lower in round two. Client dispatch measures lateness after the
simulated outbound delay. Neither clock isolates time on a run queue.

**Next design question.** Can a single confirmation protect several
old idle peers at once while rechecking each immediately before use?
Check a returning owner in the middle of the group and a queue that
drains before the last retirement. Keep the no-arrival control and
the exact survivor checks. Faster notification alone cannot remove
the cost of serial confirmation.

## Does the revised watcher qualify?

**No.** In the [first run](first.jsonl) the eighth client took
1,104.618 ms. All sends finished by 0.549 ms. Server and driver
used 79.810 and 31.936 ms of CPU over different intervals. This
ordinary build had no event log. We cannot locate the delay.
The [independent reverse](reverse.jsonl) took 762.985 ms. The
two separate eight-client comparisons above passed on that same
executable. Preserve the original miss.

With 512 places the single arrival took 64.378 / 51.174 ms against
103.466 / 147.253 for the experimental timer. With 65 arrivals wake
lost in the first order and won in reverse. Both 850 ms returns and
the complete, partial and silent 16-place cases passed. [No new
arrivals](idle.jsonl) displaced nobody. Of [26 controls](controls.jsonl)
one cost run detected EOF before writing again. No attempt was
recorded lost. Admission p99 was 1,536.60 ms across 396 admissions
and 254.51 across 419 on repetition. Keep that failed control.

Across the [forward](phase.jsonl) and [reverse](phase-reverse.jsonl)
phase trials, wake won nine of ten ordinary pairs. Median worst
replies fell from 829.103 to 771.661 ms and 834.571 to 758.829.
Median server CPU changed from 10.168 to 12.494 ms and 9.638 to
8.931. Median driver CPU changed from 107.034 to 151.285 and
24.981 to 23.790. Median settled PSS was within 23 KiB each way.
The deliberate observer pauses took verified replies from 759.949
and 757.995 ms to 1,810.520 and 1,808.160. Both failed as expected.

[Replay](replay.py) checks 529 finite polls against Lean. All 11
hints preceded the timer. At zero offset in the first order the
fallback was due 0.111 ms before the burst. The poll returned after
the start and the first positive scan followed at 0.161 ms. Without
a hint we require this order, an exact 100 ms fallback and the full
confirmation. These clocks cannot exclude an unrecorded late event.
[Controls](test_known.py) reject a missing early hint, wrong timer,
different binary, changed ownership, missing successor and a reply at
exactly one second. The earlier archive retains its own hint rule.
The logs cannot authenticate the driver, reconstruct retries or time
the server write. The burst client checks a single Connection value,
not every possible list of options.

## What was checked in the implementation?

[The build](build.py) keeps the result of the queue check optional.
[The native test](decision.py) extracts the generated helper and
compares all six inputs with [Lean](Hint.lean). Treating unknown
as empty changes one decision. No kernel error injection was needed.
[Probe](Probe.tla) starts at a full table and allows repeated
observation failures. [TLC](model.py) checks the corrected 14-state
model and reproduces the original terminal deadlock, immediate rearm
on unknown and a successful observation after two failures at tick
four. Explicit terminal stuttering repairs the model. Weak fairness
and a five-tick horizon bound this check. Progress includes reaching
the cutoff. It does not guarantee admission. See [the larger model](../MODEL.md).
Assume successful deregistration, progressing clocks and bounded
spurious events. Queue observation and retirement are separate.
The helper proof does not verify kernel behavior or the whole watcher.

## Reproduce

Use [the same tools and host setup](../#reproduce). Shipping Blood
comes from cef36ef6. Its Blood sources match 6027e479 before the
experimental changes. Use nginx 1.31.12 at 52f869bc, one process,
nine records including the listener. Its SHA-256 matched the earlier
[artifact list](../../../../../../../comparison/artifacts.sha256).
Both Blood commands explicitly request eight connections and disable
the per-address cap. Today's default would give 512. Only the strict
burst separates client and server on CPUs 0 and 1. Returning clients
share those CPUs with the listener. The host denied network namespaces,
so we serialized ephemeral loopback without the launcher.

Reviewer blood_progress ran both reverse schedules on the same host
and executables from the earlier harness at 9c89b938 with the revised
build from a94c4106, then independently checked both comparisons
from the archives. No independent machine or rebuild. The original
portable suite results belong to the earlier watcher. No upstream
test suite was run. A changed digest needs separate review.

```bash
source env.sh
p=tests.server.admission.handover.window.first_accept.retire.refill.qualification
m=$p.wakeup
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
python -B -m "$m.known.model"
python -B -m "$m.known.decision"
python -B -m unittest "$m.known.test_known" "$m.test_wakeup"
python -B -m "$m.known.replay"   # exits 1
python -B -m "$m.known.compare"  # exits 1
python -B -m "$m.known.returns"

out=$(mktemp -d)
mkdir -p "$out/shipping/db" ../scratch/wire
git archive cef36ef6 '*.blood' | tar -xC "$out/shipping"
(cd "$out/shipping/examples/blood" && blood --db "$out/shipping/db" build -o probe)
python -B -m "$p.poll.build" "$out" fresh fresh_trace
python -B -m "$m.known.build" "$out" wake wake_trace
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$out/nginx"
run_listener_trial() {
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py \
        python -B -u -m "$m.$1" "$out" "$2"
}
for mode in first idle reverse controls; do
    run_listener_trial qualify "$mode" >"$out/$mode.jsonl"
done
run_listener_trial capture first >"$out/phase.jsonl"
run_listener_trial capture reverse >"$out/phase-reverse.jsonl"
run_listener_trial known.compare "$out/nginx/objs/nginx" >"$out/compare.jsonl" 2>"$out/compare.stderr"
run_listener_trial known.returns "$out/nginx/objs/nginx" >"$out/returns.jsonl"
python -B -m "$m.known.replay" "$out"
python -B -m "$m.known.compare" "$out/compare.jsonl"
python -B -m "$m.known.returns" "$out/returns.jsonl"
```
