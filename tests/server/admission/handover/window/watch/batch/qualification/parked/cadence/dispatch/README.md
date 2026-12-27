# What if no worker is waiting for the first GET?

The [first-reply experiment](../first/) dispatched work directly
without reserving a waiting worker. On a disposable Blood server,
offer a readable inline replacement only against a positive count
of waiting workers minus queued jobs. Make at most one reservation
attempt. Keep ordinary polling responsible for silent clients, a failed
probe or reservation and saturation. Keep the connection charged until
teardown. A partial head must keep its bytes and deadline, while a
client that sent a complete GET must still get its entire reply in
under a second. Require the next GET on each surviving connection.

Compare the guarded schedule with this change at eight workers.
Also configure just one worker so that when it owns the watch no
second worker can take a job. Keep the 8/8 and 16/3 bursts, the
original 26 checks and any failed run. Do not transfer the earlier
instrumented timing result to these ordinary builds.

## Does reserving a worker help?

Keep the existing listener. Direct dispatch beat the guarded
schedule on worst reply time in eight of twenty pairs and lost
all four comparisons at the default 512 places. Every arm served
328 arrivals within a second of each connection attempt. Each
displaced exactly the expected set of 328 oldest owners. All 2,272 follow-up GETs per arm
succeeded. No measurement establishes the order of the closes
within a burst.

These are ordinary examples with **experimental** watchers from
[0eaaaf13](https://github.com/davidfowl/wirelab/tree/0eaaaf13),
before the change for large replies in #297. Each row gives the range
of the worst reply in ms across four bursts with the same setup.
"Single" configures one worker on the direct build. Both other
builds have eight workers.

| Places / arrivals | First two requests | Guarded | Direct | Single |
|---|---|---:|---:|---:|
| 16 / 3 | whole | 152.93–330.92 | 238.00–388.59 | 151.62–258.27 |
| 16 / 3 | partial | 154.12–345.04 | 153.12–253.83 | 152.44–256.74 |
| 16 / 3 | silent | 154.40–264.07 | 153.47–282.37 | 152.23–366.76 |
| 8 / 8 | whole | 759.85–860.20 | 764.32–859.23 | 846.56–862.49 |
| 512 / 65 | whole | 230.37–241.82 | 233.89–283.95 | 151.02–253.64 |

The [driver](run.py) withholds the last byte or the entire request
from two newcomers until the third gets a complete response. It
checks that neither held socket is readable before sending the
rest. The initial send stamp for a silent client marks the connection
only. The limit includes this deliberate delay. The driver checks
actual reply bytes and rejects an announcement to close. [Replay](replay.py)
rejects reversed suffix clocks, missing reuse and a response at
exactly one second. It cannot verify the bytes anew or authenticate
a rewritten archive. A single worker restricts capacity. The ordinary
builds give no count of branch executions or server event timestamps.
They impose no artificial pause in the watch.

Server CPU decreased in 12 of 20 matched bursts. At 512/65,
median server CPU through last receipt fell from 107.36 to 95.03 µs
per arrival. After settling, median process PSS went from 2,136 to
2,124 KiB. Median **client** CPU for the whole trial, including setup
and follow-ups, rose from 427.69 to 494.08 ms. Client scheduling and
queue time both affect response latency. The process clocks alone
cannot assign the difference to either.

[First run](bursts.jsonl) and [independent repeat](repeat.jsonl)
each reverse the policy order in the second block. Reviewer `root`
rebuilt direct (`dad15eb4`) at 0eaaaf13 and checked the same
guarded (`a015c442`) and single (`ae924432`) executables by digest.
The guarded baseline reused the earlier build. All three full hashes
are in [the tests](test_dispatch.py).

## Which waits still exceed one second?

All [26 earlier controls](controls.jsonl) passed on direct at eight
places. All ten returning users received replies and all twelve
waiters in the return and shift cases finished within 674.34 ms.
These results leave two other delays visible.

* Both [split workloads](../../../../../../busy.py) completed 328
  replies with eight active clients at waiter start. The waiters
  took **1,225.674 and 1,145.063 ms**. Each client already held the
  beginning of another head open. This check requires progress and
  overlap. The one-second bound on replacing silent owners does
  not apply here.
* Both [equal-work trials](../../../../../../gap/identity/cost.py)
  completed 2,048 replies without losses. Admission p99 / maximum
  went from 380.68 / 407.45 ms over 374 admissions to
  **1,109.76 / 1,212.46 ms** over 388. The verdict requires completion
  within 60 s, with the [crowded checks](../../../../../../../check.py)
  for announcements, silent losses and minimum service before closing.
  It has no one-second limit on an individual admission.

At the default capacity the [public partial-head suite](../../../../../../../../../../library/slow_heads.py)
on direct served another client after 47 ms with 160 incomplete heads.
It passed 130 split cases, 32 trickling peers (prompt client maximum
12 ms), eight refusal checks and the 11 s deadline. This need not
exercise inline replacement. Keep [two prior silent losses and the
2,731 ms wait](../../), the [cadence misses](../) and the [forced
announcements](../first/) open. Next measure whether waiting for
a place or waiting for the worker accounts for the long split
and crowded tails on the same server build.

## What exactly did the worker reserve?

[The disposable change](build.py) probes only a newly watched
one-place refill. If waiting workers exceed queued jobs and the
peer looks readable, it tries one atomic compare-and-exchange
against that signed balance. Failure, no input or a probe error
leaves the peer on the ordinary polling path. Success charges one
job. The watch clears the slot's readiness flags and offers the
guest on the ready channel outside the table lock. Using the
ordinary send helper here would debit twice. A rejected offer
returns both the credit and the guest. A worker already waiting
consumes a waiter and a job together. A worker taking a queued
job through `take_job` restores one credit. A count can change and
return to the same value. No specific worker or scheduling delay
is guaranteed.

[Lean](Offer.lean) proves the positive balance, rejection of
changed balances and the accounting identities for unbounded
integers. Assume the native signed counts fit. [The native check](boundary.py)
extracts the offer and publication from the generated watcher.
[Scripted probes](offer.blood) cover balances −1, 0, 1, 2, 8,
three poll outcomes, increments −1, 0, 1 and open or closed
channels. The real atomic operation, channel, table and job
retrieval matched Lean on all 90 samples. Removing the waiter
guard changed 28 results, charging a stale balance changed 12
and omitting the refund changed three. The first alteration also
runs the scripted increment on previously skipped probes. The
closed channel exercised rejection. A full channel shares the
return helper but was not forced. The compiler rejected the first
fixture until all paths consumed the linear guest.

[TLC](Offer.tla) checked 120 distinct states for one offer,
initially zero to two waiters and at most one outstanding report,
with one possible competing increment or decrement. The model
checks ownership, accounting and eventual completion assuming
weak fairness of the next step and an available receive path.
Stale credit, double ownership and missing refund each violated
safety. Missing parentheses in the first model accidentally
disabled progress on an unchanged balance. [The checker](model.py)
retains that 72-state stuttering counterexample. These bounds
exclude general scheduler liveness and a time guarantee.
Reviewer `root` reproduced both native and model controls at
5beb4aa6 and checked the seven replay tests at 196ac4a2.

## Reproduce

Linux x86-64, Blood 0.0.19, Lean 4.19, Python 3.12 and TLC 2.19.
Use [196ac4a2](https://github.com/davidfowl/wirelab/tree/196ac4a2)
for the recorded input tree. Incoming #297 changed the watcher.
Two baseline checks and the cadence and dispatch checks rejected
the new source. [Separate pins](../build.py) now check both
source families and every generated step. An extra space still
fails the input check. The newer direct watcher `25e9ce49` built
as `be12bb65` and also matched all 90 samples with the same
28 / 12 / 3 control differences. None of the measured latencies
transfer to that binary. Reviewer `root` repeated the native check
and passed 22 tests at d5b7b95f on the newer source. The separate
#297 large-reply checks ran on the shipping store, outside this trial.

```sh
source env.sh
z=tests.server.admission.handover.window.watch.batch.qualification.parked.cadence.dispatch
python -B -m unittest "$z.test_dispatch"
python -B -m "$z.replay"
TLC_JAR="$PWD/../scratch/tla2tools.jar" python -B -m "$z.model"
python -B -m "$z.boundary"
w=$(mktemp -d)
python -B -m "$z.build" "$w/guarded" --ordinary
python -B -m "$z.build" "$w/direct"
python -B -m "$z.build" "$w/single" --single
mkdir -p ../scratch/wire
measure_dispatch() {
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -u -m "$z.run" "$w" "$@"
}
measure_dispatch >"$w/bursts.jsonl"
measure_dispatch --controls >"$w/controls.jsonl"
python -B -m "$z.replay" "$w"
```

The host denied network namespaces. Runs used exclusive ephemeral
loopback under a shared timing lock, client on CPU 0, server on
CPU 1 with shared system quota. The control capture called the
same `controls.run(work, "direct")` directly. Replay also accepts
a second complete capture in `repeat.jsonl` with the same binaries.
These finite checks do not cover sustained traffic, the full
release suite or production integration.
