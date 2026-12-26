# Which idle decision preceded EOF?

In the [#220 integration run](../client_runqueue/README.md), client 6
lost follow-up 31 after a 65.295 ms pause. The observer expected one
candidate and found two. Its saved summary lacks the worker events
needed to distinguish them. **That loss remains unresolved.**

[#225](https://github.com/davidfowl/wirelab/issues/225) constructs two
histories with the same visible outcome. A client gets two complete
replies and then EOF on its third GET. A queued client gets a complete
reply. In one history the watcher claims the incumbent once. In the
other it claims the same connection twice.

## What happened between selections?

A disposable .NET 11 listener has one slot. After verifying the first
response we queue another client and wait for the watcher's first
candidate marker. Only then do we send the second GET. The existing
[probe](../BusyTrace.cs) controls the order of the first atomic
compare-and-swap and the worker's return from its read.

* **Stale** holds the watcher until the worker finishes the second GET
  and publishes a new idle timestamp. The swap observes that new value
  and rejects the old selection.
* **Race** holds the worker after a positive read. The watcher claims
  the old timestamp and cancels the read token. The worker resumes
  with bytes, answers the GET and publishes a new idle timestamp.

The next selection claims the new timestamp. This time cancellation
ends the idle read. We deliberately wait for the server's send shutdown
marker before attempting the third GET. We require EOF on the status
line and verify the queued reply. This control cannot measure the
probability of losing an ordinary follow-up. A successful swap alone
cannot tell us whether a worker stopped reading.

[Four fresh processes](runs.jsonl) used a single instrumented build
from 1d7910e. Each age is the watcher's scan tick minus the selected
idle tick. Timings in ms use Linux monotonic clocks. Both waiter
columns start just before its connection attempt.

| First swap | First age | Second age | Third attempt after send shutdown | Waiter accepted | Waiter verified |
|---|---:|---:|---:|---:|---:|
| Reject | 129 | 105 | 0.088 | 250.339 | 250.613 |
| Claim | 148 | 107 | 0.918 | 338.257 | 343.205 |
| Claim | 160 | 201 | 0.728 | 371.172 | 372.375 |
| Reject | 148 | 100 | 1.727 | 271.741 | 274.282 |

A [second build](repeat.jsonl) reproduced both histories. First ages
were 166, 167, 167 and 126 ticks. Second ages were 101, 100, 197 and
101. All four queued clients verified replies in 235–369 ms. Both
assembly hashes changed between temporary builds. This reproduces
the event orders without establishing byte-identical builds.

The [integration run](integration.jsonl) on `d5ba063` produced the
same two histories. The four first ages were 182, 139, 114 and 155
ticks. The second ages were 200, 265, 190 and 105. The queued clients
verified replies in 280–609 ms. As in the first two builds, all four
deliberately late attempts observed EOF.

## What does replay establish?

[Pairing](pairs.py) assumes a single serial watcher and one connection
identity. It checks each candidate and decision with the original
[timeline checker](../../../library/busy_timeline.py), keeping worker
events across the first decision. Cutting the log at that decision
would lose the second mark in the stale case. Missing or crossed pairs,
a reused stamp and ambiguous poll order fail replay. Each selection
must independently meet the 100-tick floor. The two GETs are sequential.
This checker expects the entire GET in the first idle read
and no slot reuse by the incumbent. A partial idle read could lead to a
valid response through unlogged later reads. That schedule falls outside
this control. It does not infer a decision from a client pause.

The listener has just one slot. The startup check must release it before
the original connection is accepted. The queued connection must then
record its own idle mark, whole GET read, resume and response. Removing
the queued read used to pass replay. So did moving startup release past
the next acceptance. Replay now rejects both changes. The test process
can stop partway through the queued client's teardown, and its reply
verification can precede the server's post-write log entry.

[Lean](Selection.lean) models both orders with a successful intervening
reply. It proves the resulting decisions and final state under the two
age checks and shows how checking only the old stamp can hide a 99-tick
second wait. [Replay](report.py) evaluates the model on each recorded
pair of marks and scans against both observed decisions. For every
admissible tuple of ticks, `indistinguishable` shows that both first
decisions yield the same terminal claim and shutdown in this model.
That does not imply both schedules can run at identical wall times. The model
assumes the full listener, waiter, availability checks, positive read
and final cancellation. It trusts the event hooks, Python join and
mapping to the compiled server. It gives no scheduling or latency bound.

## Reproduce

From the project root with Lean, Python and the .NET 11 SDK on Linux.

```bash
source env.sh
export DOTNET_PROCESSOR_COUNT=2
d=tests/server/admission/repeat_selection
m=tests.server.admission.repeat_selection
lean "$d/Selection.lean"
python -B -m unittest "$m.test_report"
python -B -m "$m.report" "$d/runs.jsonl"
python -B -m "$m.report" "$d/repeat.jsonl"
python -B -m "$m.report" "$d/integration.jsonl"
out=$(mktemp -d)
python -B -m "$m.run" "$out/capture"
python -B -m "$m.report" "$out/capture/runs.jsonl"
```

Capture uses the repository port lock. Each launch saves its server
log locally. The JSON lines include client clocks, all probe events
and assembly hashes. The unchanged busy-client gate in [#4](https://github.com/davidfowl/wirelab/issues/4)
still counts missing replies as failures.
