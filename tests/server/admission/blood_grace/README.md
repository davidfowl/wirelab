# Which connection should give up its worker?

[Issue #212](https://github.com/davidfowl/wirelab/issues/212) follows
[#208](https://github.com/davidfowl/wirelab/issues/208), where two Blood
workers retired before their clients tried to send again. This experiment
isolates that order on a full listener. [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
leaves the timeout to local policy.

**Changing the wait alone has a cost.** With one answered connection
and a younger silent one, the answered worker can be too young to close
and still count against the silent worker. In the first two captures,
a new client with no incumbent follow-up waited about 286 ms for a reply
with the longer wait alone. Excluding the protected connection from the
rank brought this back to about 86 ms.

## Three logged builds

[Build](build.py) copies the public example and library at 2009547 into
temporary trees. All use the [worker events](../blood_timing/probe.py)
and eight slots. All keep the 100 ms poll interval, first-request floor,
final receive check and release counter. With eight workers the share is one. In a stable snapshot with
distinct eligible start times at most one worker ranks first. The
strict age comparison alone does not break ties.

* **stock** uses the current 100 ms floor for every wait.
* **age** requires 300 ms after a response. An older waiting peer still
  counts against the worker evaluating its own rank.
* **ranked** also excludes older peers within their post-reply grace
  period from that count. All waiting peers still count toward batch size.

Both variants store twice the monotonic start plus the reply bit in one
atomic word. They assume positive nanoseconds below half the largest
unsigned 64-bit value. The two sentinel states retain their meanings.
The request loop index supplies the bit. Logs decode the original time.

[Lean](Grace.lean) proves the decision for six active workers and two
waiting peers when the younger silent one has waited at least 100 ms
and the older answered one less than 300 ms. Stock selects the older
one, age selects neither, ranked selects the younger one. All agree
when everyone is silent or every answered wait reaches 300 ms.
These are stable snapshots with a queued client, full slots, empty
receives, no pending release and no intervening change. Lean reports
propext, Classical.choice and Quot.sound. Correspondence to the source
is manual. Neither compiled code nor concurrent progress is proved.

## Reproduce

Use the repository toolchain from the root on Linux. The captures used
Blood 0.0.19 at 5e13f0cd and Lean 4.19.0 on a shared host. Namespace
creation was unavailable. The shared launcher holds the exclusive port
lock for each process. Keep Python assertions enabled.

```sh
source env.sh
d=tests/server/admission/blood_grace
m=tests.server.admission.blood_grace
lean "$d/Grace.lean"
python -B -m unittest "$m.test_report"
python -B -m "$m.report" "$d/results.jsonl"
python -B -m "$m.report" "$d/repeat.jsonl"
python -B -m "$m.report" "$d/bound.jsonl"
python -B -m "$m.run" ../fresh-grace.jsonl
python -B -m "$m.report" ../fresh-grace.jsonl
```

[Replay](report.py) exits 1 after printing the table for a lost GET,
a waiter taking at least one second or a mixed setup already at the
100 ms floor. A malformed capture raises an exception. Each run uses
six blocks covering all policy orders with a fresh process per cell.

The [driver](run.py) holds six GETs after the first byte, verifies a
seventh client's earlier response and leaves another connection silent.
It either sends a follow-up 180 ms after starting the waiter or leaves
the answered client quiet. The all-silent control staggers the last of
eight peers and retains the original one-second target. We check the
waiter's status, length and body, observe closures after 300 ms, then
complete the prefixes and exercise all survivors.

Client and worker timestamps use one Linux monotonic clock. Times are
relative to each launch. Peer numbers 1–8 are incumbents, 9 the waiter
and 10 the startup probe. The closed list uses zero-based client indices.
Accept precedes acquiring a slot. Enter follows it. Selection follows a
successful poll. A completed send does not establish receipt. Replay
checks occupancy, worker order, ages, retirement and the client clocks.
Wire assertions and the mapping from ephemeral ports to peer numbers
remain trusted capture steps.

## Results across three captures

Each entry is the median time in ms from starting the waiter through
its verified reply for six launches, in order of results, repeat and
bound. The replay also prints acceptance separately.

| Schedule | Stock | Age | Ranked |
| --- | --- | --- | --- |
| Return | 85.790 / 85.519 / 85.730 | 186.114 / 185.743 / 186.495 | 85.670 / 85.427 / 85.625 |
| Quiet | 85.434 / 85.504 / 85.529 | 286.215 / 287.040 / 286.164 | 85.714 / 85.838 / 85.577 |
| Silent | 6.345 / 2.643 / 3.050 | 9.777 / 3.482 / 2.310 | 2.344 / 2.581 / 2.771 |

All 162 waiters finished within one second. The slowest took 336.715 ms.
Exactly one incumbent closed per launch. Stock retired the answered peer
before the follow-up attempt in 18/18 returns. All 18 saw EOF. Both
variants delivered all 18 follow-ups each. The largest measured delay
past the intended send time was 5.827 ms. In the quiet case, stock and
age closed the older peer while ranked closed the younger one every time.

All three reports **exit 1**. Five mixed setups reached the initial
100 ms floor before the waiter started, one in the first capture, three
in the repeat and one in the last. Keep them in the medians. Across
both mixed schedules, all 36 stock and 36 ranked selections were logged
in the theorem's window. No age-only selection was logged there. Logs
cannot count all unsuccessful scans or establish a simultaneous snapshot.

Reviewer `replay151` independently counted the first 54 outcomes and
found an earlier replay accepted swapping the age and ranked histories.
The [controls](test_report.py) now reject assigning a continuously older
protected peer's younger replacement to age. The converse can still
escape after 300 ms when the decisions agree. The first two captures
retain only the three hashes in their headers. The final capture also
hashes the executable for every launch and checks the assignment on
replay. All three sets of hashes match. These checks assume honest
capture and cannot authenticate edited data.

Keep [#4](https://github.com/davidfowl/wirelab/issues/4) open. This
deliberately delayed return differs from normal busy traffic. Logging
and load affect timings. This does not explain earlier unobserved losses
or establish a safe production policy. Repeat with the ordinary busy
workload and measure the cost when every waiting peer has had a reply
before considering a library change.
