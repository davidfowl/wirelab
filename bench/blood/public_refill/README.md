# Does the guarded refill survive the public Blood adapters?

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) permits
asynchronous close. [WireLab's policy](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
limits which idle peers can be retired. Before changing the listener, require
the [guarded refill](../return_seat/) to preserve the public example, store,
admission and session checks. Test default limits separately from explicit
capacity. Require progress during paused work and reuse of active connections.

Keep the one-second burst target. Two 35 ms delays per observation cycle
should still be visible as a miss with eight arrivals. Check that the
delay actually occurs in the watcher, independently of client timing.
No delayed binary can count towards ordinary performance.

## Where the time went

A burst of eight waiters behind eight owners is much harder than
65 behind 512. The smaller table can give up just one place per turn.
The larger one can give up 64, with fresh checks for each. Seven waits
between turns dominate the small case. Giving up an extra connection
to save a turn would violate the retirement rule.

On 9eb7bbdd the ordinary example matched the [previous session build](../return_seat/session/)
byte for byte. Both [eight-place blocks](wide-controls.jsonl) passed all
26 checks together, including the crowded and cost cases that previously
[lost two requests](../../../tests/server/admission/handover/window/watch/batch/qualification/parked/).
The two cost runs took 1,003 and 843 ms of server CPU and 1,386 and
1,634 ms of client CPU. Peak RSS was 2,608 and 2,604 KiB. Maximum
admission times were 317 and 544 ms. These are short samples on a shared
host. They cannot establish a CPU improvement. The [13 bursts](bursts.jsonl)
retired exactly one original per arrival, checked reuse of every survivor
and newcomer, and finished 242 admissions within 151 ms. Those bursts
do not include eight behind eight.

In the [separate instrumented 8/8 runs](delay.jsonl), we asked the watcher
to pause 35 ms before recording refill completion, then another 35 ms
after its next poll. All eight newcomers on each run got a second reply.
The eighth admission still failed twice. Times below start immediately
before that client's connect. All columns are in milliseconds.

| Extra idle time | Connect and send | Earliest with minimum holds | Earliest with observed holds | Before accept | Kernel first byte, lower estimate | Reply verified |
|---:|---:|---:|---:|---:|---:|---:|
| 0 | 0.026 | 994.402 | 1,010.059 | 1,024.344 | 1,024.708 | 1,025.092 |
| 40 | 0.050 | 995.195 | 998.832 | 1,008.830 | 1,008.990 | 1,009.893 |

The server had yet to call accept at the deadline in both cases.
The first failure follows from the measured refill intervals alone.
The second needs some of the additional time between turns. Simply
reading the response earlier cannot recover either missed deadline.

Reviewer `blood_progress` independently rebuilt the four public programs
from 250924bb and the delayed probe, using the driver at 89957367.
All five hashes matched. The five public cases passed, with all 511
partial heads preserved and the waiter served in 151 ms. The
[repeat](repeat.jsonl) retained the same two late eighth replies,
1,061 and 1,079 ms. The pre-accept stamps were 1,056.730 and
1,076.531 ms. Measured refill intervals give lower bounds of 1,046 and
1,024 ms. At the second offset even the minimum intervals imply
1,003 ms because the first observation came later. All 16 successors
were usable again. The reviewer also checked the five offline tests
at ca1754a2 before we added their two observations to replay.

[Floor.lean](Floor.lean) checks a lower bound in nanoseconds. Starting at
the first notice, allow 50 ms to confirm demand. After each of the next
seven admissions, the interval from the server's accepted peer stamp to
recorded completion is at least 35 ms. Each completion starts a 100 ms
minimum wait before the next turn. That makes 50 + 7 × 135 = 995 ms.
The second pause can overlap this wait. Adding it twice would exaggerate
the bound. The notice can precede the last client's start.

[Replay](replay.py) feeds the actual stamps to Lean and checks both bounds
against the stamp **before** taking the listener socket for the last accept.
It checks each added pause after poll return, the warmup workers, 28
[paired deadlines](../../../tests/server/admission/handover/window/first_accept/retire/refill/qualification/wakeup/pair/)
and 91 poll calculations over both runs. Timestamps cannot distinguish sleep from
preemption. Kernel times use Linux SO_TIMESTAMPNS and assume a stable
offset within each sampled wall/monotonic bracket. The proof assumes
ordered, nonwrapping clocks. It gives no upper bound on scheduling.

## Public checks and integration

The [ordinary adapters](public.txt) passed all six required [portable
server profiles](servers.json), 374 schedules plus 3,486 server handoffs
and 48 request body schedules. EOF and client profiles remain untested
here. Three launches reused all 511 idle peers with a slot free. At
capacity, 511 partial heads survived. The extra-slot control passed free
reuse but failed to retire anyone at 512. The default idle test allows
up to 64 retirements. The separate 512/1 burst requires exactly one.

With eight slots the listener waited for a paused upload to release
capacity. With room, the store served a new client in 57 ms during 20
stalled replies. The slow reader crowd test completed 23 of 100 large
replies, within its existing bounded-memory acceptance range. The two
session adapters closed on response three for both fixed and chunked
requests. These checks only cover the listed workloads.

The [control preparation](controls.py) only operates on the pinned
candidate in a disposable tree. Checking the queue once more can hide
an intentionally missing first check. Force a positive observation and
remove the final queue veto together. Bypassing just the retirement
budget still stops after the sole waiter is served. Use the historical
whole-table fault with the original final poll. This tests over-retirement
as a whole, without isolating a budget defect.

The unaltered idle checks passed and the [seven adapted faults](controls.txt)
were caught. The partial-head change failed on a ten-second wait, which
satisfies the existing unspecific error check. This does not show which
socket closed. Skipping the demand checks cost one peer with nobody waiting.
The whole-table fault closed eight for one arrival. However,
[removing only the final veto](veto.py) [passed every idle test](veto.txt).
Both previous observations still ask about demand. This suite alone cannot
establish the last check happened. Keep the earlier
[ownership and generation controls](../return_seat/) too.

**Decision for [#303](https://github.com/davidfowl/wirelab/issues/303).**
Retain the shipping listener and all deadlines. The independent review
confirmed that the two historical source checks reject a new watcher
as their baseline. Before integration, keep generating the original time
variants from a pinned preimage, check the new sources independently
and run the five handover changes as well as these idle controls.
Coordinate with #270 and #297, update policy and architecture, and
rerun the full cross-language server checks. This trial changes no
shipping code, CI or release decisions.

## Reproduction

Use Linux x86-64, Blood 0.0.19, Lean 4.19.0 and Python 3.12.14 with
assertions enabled. Source `env.sh` in the repository root. Point
`TLC_JAR` at the repository pin. The host denied network namespaces.
We serialized loopback with an absolute lock path shared by all agents.
Use the namespace launcher on hosts that support it. Other builds were
running on this machine. Keep failure output and interrupted files.

```sh
k=bench.blood.public_refill
q=tests.server.admission.handover.window.watch.batch.qualification
python -B -m unittest "$k.test_replay" bench.blood.return_seat.test_replay \
  "$q.test_controls" "$q.parked.test_parked" "${q%.*.*}.test_watch"
python -B -m bench.blood.return_seat.model
python -B -m bench.blood.return_seat.decision
python -B -m "$k.replay"   # exits 1 for all four eighth-client misses
```

Use fresh, executable temporary storage. Keep the two builds separate.

```sh
out=$(mktemp -d)
export TIMING_LOCK="$PWD/../scratch/wire/timing.lock"  # use the shared lock on your host
mkdir -p "$(dirname "$TIMING_LOCK")"
python -B -m "$k.build" "$out/base"
python -B -m "$k.build" "$out/diag" --delay
app="$out/base/refill"
python -B -m "$k.controls" "$app"
python -B -m "$k.veto" "$out/veto"
measure_public() {
  flock "$TIMING_LOCK" taskset -c 0,1 python -B "$@"
}
(
  cd "$app" || exit 1
  for case in defaults extra isolated overlapping; do
    measure_public -m "$q.public" "$case"
  done
  measure_public -m tests.library.session_control blood standard --pair src/blood/wire examples/blood/hello
  measure_public -m tests.library.slow_bodies blood
  measure_public -m tests.library.slow_replies blood
  measure_public conformance/suite.py conformance/project.json --servers-only Blood > "$out/servers.json"
  taskset -c 4 python -B evidence/check-idle-slots.py blood
  BLOOD_EXAMPLE="$out/veto/refill/examples/blood/hello" measure_public -m tests.library.idle_slots blood
)
mkdir -p "$out/wide/examples/blood"
cp "$app/examples/blood/hello" "$out/wide/examples/blood/probe"
measure_public -m "${q%.*}.controls" "$out" --wide > "$out/wide-controls.jsonl"
measure_public -m "$q.parked.check" "$out" --capture "$app/examples/blood/hello"
measure_public -m "$k.capture" "$out/diag" > "$out/delay.jsonl"
python -B -m "$k.replay" "$out"
```
