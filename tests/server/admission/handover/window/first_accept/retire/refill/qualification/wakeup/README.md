# Can a full listener notice the first arrival sooner?

## Expectations before measurement

At eight places only one eligible owner can leave per turn. A queued
burst needs at least 750 ms for eight confirmations and the spaces
between them. In the [clock trial](../poll/) the first positive scan
could consume another 100 ms. Use the same full-workspace candidate
and test one change to how the watcher learns about new demand.

When a full scan finds an eligible owner, no claim and no queued peer,
keep listening for an arrival. On notification advance only the next
observation. Keep the timer fallback. Suppress this shortcut during
a confirmation and after any successful refill until its scheduled
next observation. Recheck occupancy, eligibility and demand. Keep
the 50 ms grace, 100 ms turn spacing, final readiness check, age,
oldest selection, handover protection and all upload and reply exclusions.
Never retire in response to the notification itself.

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
allows asynchronous close. Require the stricter [local policy](../../../../../../../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot).
Test the existing one-second target for **each** arrival through
verification, the exact set of displaced owners and every successor
GET. Vary the phase of arrival in the 8/8 burst. Expect an earlier
first observation, unchanged minimum spacing and no new losses.
Include a full listener without a new arrival. Keep all previous
failures. No production source changes.

## What did the earlier wake buy?

**We can get most of the first 100 ms back.** The original timer
stays in place. An arrival can now cause a fresh observation before
it expires. With the normal full table and one arrival the wait fell
from roughly 150 ms to 51 ms in both orders. With 65 arrivals the
difference was small and reversed direction.

Keep this first version experimental. [Independent review](known/)
found that it treats an unknown observation like an empty queue.
The revised decision and its results are separate. Neither changes
the shipping watcher.

Reviewer blood_progress rebuilt the public example and adapters
with this first change. The portable suite passed 374 server schedules,
3,486 handoffs and 48 request-body schedules. The idle-slot check
reported 52 ms with idle owners, 51 ms with silent ones, 152 ms with
seven partial requests and no descriptor growth. The outer wrapper
returned 1. The saved suite status, parsed results and idle output
were checked separately. These checks do not cover the revised build.

[Scheduling the following observation from both clocks](pair/)
preserved one retirement per scan. It absorbed some artificial delay
but still missed all four deliberately delayed eighth replies. The
ordinary eight-client result reversed between runs.

### Why not just accept?

An earlier wake buys information. It cannot supply a slot. As in
[nginx's bounded drain](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c#L1405-L1442),
we limit which reusable connections can give way. WireLab also
requires a full table, evidence of demand and a second positive
check. The [existing policy comparison](../../../../../../../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
informed this choice. No new upstream execution.

The [disposable watcher](build.py) adds one flag on the watch.
After an empty check it keeps the existing level-triggered listener
registration or requests it again. No extra thread, poll set or
connection slot survives the turn. On a listener event welcome
clears the flag and makes the next scan due. If a slot has meanwhile
opened, normal acceptance still applies. Otherwise make_room must
check the queue and select again. A failed confirmation clears the
notice and uses the full interval. An accept retry, handoff or
registration failure disarms the hint. Once saturated demand has
been noticed, the original grace, readiness and refill paths apply.

### Same burst in both orders

[Forward](first.jsonl) and [reverse](reverse.jsonl) runs each
checked 11 cases. Times are the worst individual replies in ms
from just before connect through verification. Both approaches
retired exactly the expected set and served another GET on every
new and surviving connection.

| Places and arrivals | Timer first / reverse | Wake first / reverse |
| --- | ---: | ---: |
| 8 and 8 | 874.253 / 913.884 | 775.719 / 754.447 |
| 512 and 1 | 149.563 / 145.148 | 51.239 / 50.833 |
| 512 and 65 | 157.364 / 146.857 | 151.105 / 149.506 |

The wake build also passed the 16-place tests with complete, partial
and silent first requests. Both answered the 850 ms return and the
new waiter. With [no new arrivals](idle.jsonl) neither closed an
owner. All [26 original controls](controls.jsonl) passed. The cost
checks recorded no lost or noticed closes across 372 and 404
admissions. Their respective p99s were 591.49 and 230.88 ms.

### Does it only work at one point in the timer cycle?

[Capture](capture.py) adds 0, 20, 40, 60 or 80 ms to the existing
300 ms pre-burst pause. The [first](phase.jsonl) and [reverse](phase-reverse.jsonl)
series each include an ordinary pair and traced pair per phase.
Each cell below covers five fresh processes. Times are in ms.
The reply columns summarize the worst of eight per launch. Other
columns give the latest send across the five, median server and
driver CPU per burst, and median settled process PSS in KiB.

| Ordinary | Median | Worst | Last send | Server CPU | Driver CPU | PSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Timer first | 869.245 | 1,557.327 | 61.477 | 32.778 | 79.347 | 1,901 |
| Wake first | 764.760 | 863.369 | 3.306 | 9.365 | 67.396 | 1,894 |
| Timer reverse | 797.049 | 868.939 | 1.069 | 7.701 | 48.597 | 1,925 |
| Wake reverse | 760.618 | 779.266 | 3.269 | 8.192 | 52.900 | 1,945 |

Nine of ten ordinary pairs favored wake. At zero offset in reverse
it lost by 11.8 ms. Timer clients 3–8 missed in the first 40 ms case.
That binary had no event log. Do not infer where they waited from
a different process. The server CPU clock covers the burst through
the last client observation. Driver CPU includes warmup and successors.
PSS measures retained pages including a share of shared pages, excluding
kernel sockets. These observations do not measure allocation traffic.
CPU and memory differences reversed. Different starts, concurrent
builds and a shared CPU quota prevent a general speed claim.

The median first positive observation after client 1 started moved
from 60.190 to 0.906 ms in the first traces and from 40.225 to 0.317 ms
in reverse. Across ten ordinary wake traces and two observer controls,
eleven scans beat their former timer. In the other, the hint itself
was already 0.956 ms past due. [Lean](Arrival.lean) bounds the lead
by one fallback interval, assuming ordered, nonwrapping samples, a
fixed 100 ms fallback and the same 50 ms grace. An earlier scan
does not imply an equally early completion.

### How much can the observer add?

The traced pair also peeks at a byte with Linux SO_TIMESTAMPNS and
keeps the original full-response verification. Match local peer to slot
and accept timestamp as in [the earlier trace](../poll/). Estimate the
first packet timestamp in monotonic time with realtime readings
bracketed by monotonic samples just before and after the peek. This
assumes stable clock offset from delivery through observation.
Coalescing can change which packet supplies the stamp. It cannot time
the actual write or the last byte.

A separate control pauses the observer for 1.05 s after verifying all
eight responses but before returning the last result to the driver.
The eighth response checked out at 758.677 and 760.311 ms. The
original deadline still failed at 1,808.831 and 1,810.730 ms. Keep
both control misses separate from the six ordinary misses.

[Replay](replay.py) checks 523 finite polls and all 12 hints against
Lean and retains both kinds of failure. [Tests](test_wakeup.py)
corrupt an event, timer, grace, packet timestamp and observer delay.
Moving the inferred timestamp within the allowed ordering can pass.
[The model](MODEL.md) covers the timer and stale notifications with
explicit bounds and limitations.

## Reproduce

Use Linux x86-64, Blood 0.0.19, Python 3.12, Lean 4.19 and the pinned
TLC jar. Both builds use the full workspace at 6027e479, with identical
Blood sources to d00f7bf3. Reviewer handoff_model independently ran the
reverse orders from an archive of 9c89b938 on the same host with the
same four hashed executables. Network namespaces were denied here.
We omitted the launcher and serialized ephemeral loopback with the
timing lock. Keep every capture even on nonzero exit.

```bash
source env.sh
p=tests.server.admission.handover.window.first_accept.retire.refill.qualification
m=$p.wakeup
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
python -B -m "$m.model"
python -B -m unittest "$m.test_wakeup" "$p.poll.test_poll"
python -B -m "$m.replay"  # archive exits 1

out=$(mktemp -d)
mkdir -p ../scratch/wire
python -B -m "$p.poll.build" "$out" fresh fresh_trace
python -B -m "$m.build" "$out" wake wake_trace
arrival_trial() {
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py \
        python -B -u -m "$m.$1" "$out" "$2"
}
for mode in first controls idle reverse; do
    arrival_trial qualify "$mode" >"$out/$mode.jsonl"
done
arrival_trial capture first >"$out/phase.jsonl"
arrival_trial capture reverse >"$out/phase-reverse.jsonl"
python -B -m "$m.replay" "$out"
```
