# Can an early queue check absorb a late wakeup?

At eight places the [local rule](../../../../../../../../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
allows only one retirement per scan. Do not combine two retirements.
[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
allows idle closure. Keep the stricter one-second target from each
connect through complete verification, no surprise closes and another
GET on every surviving and new connection.

After a successful refill with continued demand, try scheduling the
next first observation as soon as both the refill is complete and a
whole interval has elapsed since the previous first observation.
Preserve at least 100 ms between first observations, 100 ms from
refill to the next decision, 50 ms of confirmation, and all eligibility,
claim, queue, handover, ranking and last-read checks. Never infer that
demand persisted from one check to another. Keep one turn at a time.

Compare with the [earlier wake](../known/) in both orders. A punctual
burst still needs at least 750 ms. Expect fewer additional delays
when a late refill is followed by a late first observation. Test a
controlled delay, no remaining demand, reuse during confirmation and
the original admission and cost checks. Preserve all misses. Use only
disposable builds.

## What changed?

**The earlier observation absorbed some delay. It did not buy a
repeatable speedup on ordinary sockets.** Keep the shipping watcher.
All 32 ordinary comparisons and qualification cases passed across
the two orders. Under the deliberate delays, even the earlier check
left client eight late in all four bursts.

The [previous watcher](../known/) waits 50 ms from completing a
refill before it starts the next confirmation. That is useful when
everything happens on time. If the previous turn ran late, some of
that wait has already elapsed on the first observation's clock.

[This build](build.py) remembers two timestamps in the watch, with
no new per-connection storage. Let N be the first positive scan and
F the time after a successful full refill with continued demand.
Request the next observation at the later of F and N + 100 ms.
If that observation at N′ is positive, confirm at the later of
F + 100 ms and N′ + 50 ms. The ordinary watch loop handles both.
A late step can consume slack once. It cannot authorize two quick
retirements. Eligibility and demand can go away before either check.
A readable peer still goes to service. A stopped, partial or
unsuccessful refill never enables this shortcut.

For example, let the first observation be at 0, the first decision
at 50, and refill complete at 85 ms. Then delay the next observation
by 35 ms beyond its timer. The previous watcher would look at 170
and confirm at 220. This one can look at 135 and confirm at 185.
Both wait 100 ms or more from completion to the next decision.

## Do ordinary clients benefit?

[First](first.jsonl) and [reverse](reverse.jsonl) maxima in ms.
Each new client's own clock covers connect through complete verification.
Both builds closed precisely the expected set and passed a further
GET on every survivor and newcomer. With no new clients neither closed
an owner. The checks identify the set, not the order of closes.

| Places and arrivals | Previous wake | Paired clocks |
| --- | ---: | ---: |
| 8 and 1 | 53.185 / 51.214 | 52.555 / 107.376 |
| 8 and 2 | 154.678 / 155.547 | 153.427 / 167.535 |
| 8 and 8 | 775.243 / 768.827 | 771.134 / 776.723 |
| 512 and 1 | 52.464 / 50.912 | 53.233 / 54.859 |
| 512 and 65 | 143.505 / 151.829 | 139.315 / 122.551 |

At eight arrivals the final sends on the paired build took 4.523
and 0.408 ms from burst start. Server CPU per burst was 15.139 /
18.353 ms against 50.787 / 14.757. Driver CPU including setup and
successors was 32.167 / 36.385 against 95.863 / 19.310. Settled
PSS was 1,891 / 1,935 KiB against 1,919 / 1,930. These differences
reverse. No allocation measurement. The one-arrival case exercises
no acceleration and still varied by more than 50 ms. Builds and the
driver shared the host. No supported speed or memory ranking.

Both 850 ms returns and all six complete, partial or silent 16-place
cases passed. So did all [26 original controls](controls.jsonl).
The cost runs had no noticed or lost closes and admission p99 of
709.55 and 257.98 ms across 399 and 417 admissions.

[Four separate waves](returning.jsonl) asked the second owner to
write again after the client verified the first newcomer's reply.
In all four the owner got a complete reply announcing closure and
the second newcomer got its reply within 157 ms. All eight remaining
connections answered again. This tests a possible return between
admissions. The [driver](returning.py) cannot tell which server
check coincided with the write.

## What if the watcher is late twice?

Trace the existing bounded 8/8 burst at offsets 0 and 40 ms. In the
delay controls, request a 35 ms pause before recording F, then 35 ms
more when the next observation is due. This deliberately delays the
watcher. A timely first 50 ms and seven turns each taking at least
135 ms already consume 995 ms from the first notice. Little time is
left for dispatch and delivery. No clock bound guarantees an actual
wake. Retain the unmodified per-client deadline.

| Slowest verified reply, ms | Previous 0 | Paired 0 | Previous 40 | Paired 40 |
| --- | ---: | ---: | ---: | ---: |
| [First](trace.jsonl) | 766.844 | 799.941 | 780.428 | 795.023 |
| First with pauses | 1,289.788 | 1,030.328 | 1,307.725 | 1,005.710 |
| [Reverse](trace-reverse.jsonl) | 866.450 | 754.133 | 759.682 | 752.748 |
| Reverse with pauses | Announced close | 1,024.491 | 1,286.322 | 1,020.503 |

All four paired misses were late before acceptance. The earlier
end of the recorded accept interval was 1,005.138–1,029.738 ms
after that client's start. In contrast the previous listener in
the first delayed 40 ms case accepted client six by 965.601 ms.
Its worker started at 1,001.003 ms. That delay cannot be explained
solely by late client verification.

Keep all eleven late replies on the completed traces. The other
control stopped when a new reply announced closure. Only five
verified kernel observations preceded the last three accepts.
The burst did not return client stamps or displacement results.
Count the failure separately. Do not infer the remaining deadlines
or which server decision produced the announcement.

## How close is the check to the code?

[Lean](Pair.lean) proves the earliest allowed deadlines and the
conditional saving when wake lateness is held fixed. Moving up the
observation can save at most the smaller of the extra lateness and
the head start, which is capped at 50 ms. This does not predict
lateness under a different schedule. The [native check](decision.py)
extracts both generated Blood functions and the actual constants.
All twenty boundary pairs matched Lean. Dropping the refill floor
changed ten decisions. Assume monotonic, nonwrapping clocks.

[Replay](replay.py) matched 56 paired deadlines and 342 polls to
Lean on the 15 complete traces. It links ports, owner stamps, final
checks, acceptance, worker start, packet timestamp brackets and
client verification under the [previous clock assumptions](../#how-much-can-the-observer-add).
The [tests](test_pair.py) cover timing, pressure, displacement,
missing records and the failed prefix. Moving a packet time within
its bracket can pass. Losing an unrelated setup poll can also go
unnoticed. No inferred timestamp proves the write time. [TLC](MODEL.md)
checks disappearance of demand and returning readers under explicit
bounds. Neither check establishes all possible schedules.

The [portable suite](suite.json) passed 374 server schedules,
3,486 server handoffs and 48 request-body checks with the paired
[example and adapters](portable-hashes). The first adapter build
rejected a symlink for the example. A regular copy of the identical
executable worked. [Idle checks](idle.out) recorded no descriptor
growth. These runs used the same host. The shipping listener was
unchanged. Keep the earlier ordinary misses and the release gates open.

## Reproduce

Linux x86-64, Python 3.12, Blood 0.0.19, Lean 4.19, pinned TLC.
Source c49d9c92 has identical Blood inputs to 6027e479. The earlier
wake binary was reused by digest. Reviewer handoff_model ran the two
reverse schedules from a separate dbbee30c archive on the same host
with the same native binaries and independently checked the clocks.
No clean-machine rebuild. The host denied network namespaces. We ran
without the launcher using ephemeral loopback and a shared timing
lock. Allow the trace commands and archived replay to return 1.
Record both standard error and output even on failure.

```bash
source env.sh
m=tests.server.admission.handover.window.first_accept.retire.refill.qualification.wakeup
p=$m.pair
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
python -B -m "$p.decision"
python -B -m "$p.model"
python -B -m unittest "$p.test_pair" "$m.known.test_known" "$m.test_wakeup"
python -B -m "$p.replay"

out=$(mktemp -d)
mkdir -p ../scratch/wire
python -B -m "$m.known.build" "$out" wake
python -B -m "$p.build" "$out" pair pair_trace prior_trace pair_delay_trace prior_delay_trace
paired_trial() {
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py "$@"
}
for mode in first controls reverse trace trace-reverse; do
    paired_trial python -B -m "$p.capture" "$out" "$mode" >"$out/$mode.jsonl" 2>"$out/$mode.err"
done
paired_trial python -B -m "$p.returning" "$out" >"$out/returning.jsonl"
python -B -m "$p.replay" "$out"

d="$out/pair"
git archive c49d9c92 conformance | tar -xC "$d"
cp "$d/examples/blood/probe" "$d/examples/blood/hello"
(cd "$d/tests/library/blood" && blood --db "$d/db" build -o checks)
(cd "$d/comparison/boundary/blood" && blood --db "$d/db" build -o store)
paired_trial sh -c 'cd "$1" && python -B conformance/suite.py conformance/project.json --servers-only Blood' sh "$d"
paired_trial env BLOOD_EXAMPLE="$d/examples/blood/hello" python -B -m tests.library.idle_slots blood
```
