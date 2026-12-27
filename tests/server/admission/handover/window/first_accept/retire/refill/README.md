# Can the delayed return and a full queue both succeed?

Keep all [previous misses](../). Use one disposable Blood watcher
with the 400 ms wait after a handover during idle, the existing
600 ms floor, and the [guarded refill cadence](../../../watch/batch/qualification/parked/cadence/).
Require the 850 ms return to receive an announced reply. Expect
the new waiter before one second. With a persistent queue and no
handover, after each eligible vacancy immediately accept at most
one replacement before looking again. Aim for eight replacements
in eight places, and for one or 65 in 512 places. Demand **every**
first reply in under one second, exactly as many originals closed
as arrivals, oldest first, and a successful successor on each
survivor and newcomer. Test full, partial and silent first requests
in the 16/3 schedule. Check native idle order on a separate build.

## Two policy changes, one listener

All 12 ordinary bursts on the combined candidate met those targets.
The earlier wait by itself failed the 8/8 deadline twice and displaced
too many peers in all four 512-place bursts. **The candidate remains
experimental.** The [full-workspace follow-up](qualification/) missed four first replies at 8/8. Preserve [the earlier misses](../), including those
in the [parked-body trial](../../../watch/batch/qualification/parked/).

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
permits idle closure. Keep the [local rule](../../../../../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
and strict deadline. In [the combined build](build.py), protect the
longest waiting eligible client through the later of idle plus 600 ms
and handover plus 400 ms when that handover occurred during its idle
period. The budget counts ordinary candidates before the veto,
excludes closing, partial and parked work and caps each turn at
64. A vacancy stops further retirement until an accept restores
full occupancy. After a full successful turn with continuing demand,
schedule a fresh look in 50 ms, then still require 50 ms to recheck.
A stalled accept, a new handover or a claim can interrupt this path.
There is no direct dispatch or change to the network or worker limit.

Worst time in ms from starting a new connection to checking its
complete reply. The [second capture](repeat.jsonl) reversed the
[first order](first.jsonl). Each completed wave checked every
remaining connection by sending another GET.

| Places / arrivals | Wait only | Combined | Closed each run, wait / combined | Combined follow-ups each |
|---|---:|---:|---:|---:|
| 8 / 8 | 1,212.282 / 1,248.990 | 851.250 / 834.700 | 8 / 8 | 8 |
| 512 / 1 | 152.033 / 161.176 | 144.938 / 69.212 | 64 / 1 | 512 |
| 512 / 65 | 217.547 / 313.600 | 232.243 / 219.991 | 128 / 65 | 512 |

The 16/3 comparison used the combined watcher. Whole requests took
250.992 and 290.091 ms at worst. When the first two clients held
back one byte until the third received its reply the maxima were
269.671 and 266.628 ms. Holding back both whole requests gave
152.122 and 257.344 ms. All three schedules closed the three
oldest originals and verified 16 successor GETs each time.

Reclaiming fewer slots preserved **252** extra original connections
across the four full-size bursts. This does not establish a CPU win.
At 512/65 the wait-only / combined server CPU per arrival through
last receipt was 152 / 43 µs, then 143 / 171 µs. The driver used
367.7 / 298.7 ms then 637.1 / 894.8 ms over the whole trial including
setup and follow-ups. After settling, server PSS was 2,158 / 2,166
and 2,123 / 2,111 KiB. We did not measure allocation or peak kernel
memory. These measurements share a host and include scheduling noise.

## A successful return with an invalid setup

In the [850 ms return](../) the combined watcher answered the owner
with an announced close and the new waiter took 340.208 ms. Reverse
order also gave a successful return but the waiting GET was sent
**239.453 ms after** the intended return. The strict clock check
rejects that setup. Delaying the client can change who is waiting.
In the [independent retry](retry.jsonl) both waiters sent before
the target, the combined one taking 238.366 ms to receive its reply.
The earlier wait alone also covered the return in all three runs.

All [26 original controls](controls.jsonl) passed on the combined
example. Both sets of 2,048 replies completed with no lost request
or silent EOF. First-reply p99 / maximum were 314.70 / 446.47 ms
over 413 admissions and 666.32 / 721.63 ms over 355. The 12 waiters
in the return and shift tests took at most 675.823 ms. Split requests
kept all eight owners active, so the 1,088.671 and 1,172.519 ms waits
meet the [separate overlap and progress check](../../). The one-second
requirement for silent incumbents stays in place.

## Did the actual oldest idle clients leave?

A [separate diagnostic](trace.py) emits accepts with their slot,
accept stamp and requested count, both positive scans, the full
eligible cohort at each budget calculation and the actual guest
after the last poll and vacancy. The [three traces](trace.jsonl)
matched 11 [turn budgets](../../../watch/batch/Batch.lean) and
74 individual [Lean selections](Rank.lean). At 512/65 the first
turn retired clients 0 through 63, then the next retired 64.
Client 64 went idle 2.269 ms after 63. This captures one actual
ordering. It cannot resolve the [older untraced reversal](../).

[Replay](replay.py) associates warmup order with accept order
because each initial GET completes before the next connection
opens. It tracks later owners by slot and accept clock, checks
a single inline accept between forced departures, and verifies
every original client is in the snapshot until displaced. Lower
slot index breaks an idle-time tie. Lean proves the integer key
preserves both comparisons and chooses a minimum. The simulation
of a turn assumes a fixed queue, persistent eligibility, no
cancellations or rescues and a fresh cohort at each new turn.
The capture cannot distinguish a real vacancy from a consistent
rewrite of the records. It does not time ordinary server actions.
Tracing adds work, including output under the table lock. Its
8/8 maximum was 955.354 ms.

The [time model](../Delayed.tla) and [vacancy model](../../../watch/batch/departures/Admission.tla)
remain separate. TLC checked 149 and 60 states for the two time
rules and 146 states for four slots and up to three arrivals,
including voluntary departures. All six earlier counterexamples
remain. They cover a shorter wait, a too-late return, a skipped
poll, a stale vacancy and two batch closures. Progress assumes
weak fairness of the modeled actions. Neither model bounds host
scheduling or proves the complete listener. The native helper
matched Lean on 141 cases with 2 and 9 differences on deliberate
changes. [Additional tests](test_refill.py) catch a reassigned
owner, younger choice, early next scan, lost inline refill and a
reply exactly at the one-second boundary.

## Reproduce

Use Linux x86-64, Python 3.12, Blood 0.0.19, Lean 4.19 and TLC 2.19.
The untraced watcher `79d99a2c` and example `8aa6876a` were built
at [47f9a747](https://github.com/davidfowl/wirelab/tree/47f9a747).
Reviewer `root` reproduced both digests in a separate build and
ran reverse and retry against the same checked binaries. At d6f19676
the reviewer reproduced nine tests, 11 turn and 74 rank comparisons
with Lean, and all seven failed rows. The
earlier wait-only example was `81a2e8ee`. The diagnostic watcher
and executable were `a3a6d2d8` and `dd170514`. The first diagnostic
build needed the output capability on the budget function and
through the listener call chain.

```bash
source env.sh
p=tests.server.admission.handover.window
h=$p.first_accept.retire
m=$h.refill
export TLC_JAR=$PWD/../scratch/tla2tools.jar
python -B -m unittest "$m.test_refill"
python -B -m "$h.boundary"
python -B -m "$h.model"
python -B -m "$p.watch.batch.departures.model"
python -B -m "$m.replay"
```

Archived replay exits 1 for six previous-policy failures and the
invalid setup. For fresh finite captures save output even on exit 1.
The host denied network namespaces. We omitted `python tools/netns.py`
and used exclusive ephemeral loopback under the shared timing lock.

```bash
out=$(mktemp -d)
python -B -m "$h.build" "$out/plain" --plain
python -B -m "$m.build" "$out/joint"
python -B -m "$m.trace" "$out" --build
mkdir -p ../scratch/wire
run_refill() {
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -u "$@"
}
run_refill -m "$m.capture" "$out" >"$out/first.jsonl"
run_refill -m "$m.capture" "$out" --reverse >"$out/repeat.jsonl"
run_refill -m "$m.capture" "$out" --controls >"$out/controls.jsonl"
run_refill -m "$m.trace" "$out" >"$out/trace.jsonl"
run_refill -c '
import json, sys
from pathlib import Path
from tests.server.admission.handover.window.first_accept.retire.capture import sample
for name in ("joint", "plain"):
    print(json.dumps(sample(Path(sys.argv[1]), "shift", name)), flush=True)
' "$out" >"$out/retry.jsonl"
python -B -m "$m.replay" "$out"
```
