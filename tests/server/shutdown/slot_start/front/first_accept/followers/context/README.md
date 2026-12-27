# Can the launcher's queue drain before all slots attempt accept?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) · [Deferred publication](../)

## Expected behavior before running

Keep the [local capacity assertion](../../../../../../../../tests/server/simulation/ListenerSchedules.cs#L39-L66).
After successful registration and publication with no stop, draining
the scripted context must expose one first accept attempt per slot.
A synchronous retry still counts as one attempt before clock advance.
The launcher's context must own all work that the drain needs. Do
not wait for the thread pool or weaken the assertion.

With .NET 11 runtime async, compare the shipped stored launch task
and a temporary owner yielding once to the captured context before
releasing followers. Both must pass the same 1,000 listener schedules.
As a control remove context capture on the owner yield and check where
publication actually runs. Preserve the historical failures. A lucky
pool turn could mask an off-context continuation. Separate the evidence
of scheduler ownership from simulated capacity and live latency.

## Results

The captured owner preserved the first capacity check here. **Keep
the shipping launch.** These checks establish neither a first-reply
improvement nor progress with a host that stops pumping its context.

| .NET 11 release build | Unchanged listener schedules | Accepted | Retries | Retired after a reply | Drained / timed out |
| --- | --- | ---: | ---: | ---: | ---: |
| Stored launch task | 1,000 passed | 4,503 | 256 | 491 | 500 / 500 |
| Captured owner | 1,000 passed | 4,503 | 256 | 511 | 500 / 500 |
| Detached owner | Failed seed 0, four slots, wrong accept capacity | — | — | — | — |

Both successful runs retired 1,000 peers and used 500 borrowed listeners.
The difference in reuse counts matters. An extra context callback can
change the simulated order even with the same random seed. These are
scripted requests. The accepted counts give no throughput estimate.
The [earlier capacity failures](../#where-did-the-simulation-fail) remain.

[First traces](first.jsonl) and [independent reverse traces](review.jsonl)
cover startup seeds 0–3 with four, two, five and three slots. Reviewer
native_build rebuilt df97057d from a separate archive. The 20 traces
matched by mode and seed apart from build hashes. The reviewer also
reproduced both 1,000-schedule passes and the detached seed 0 failure.

| Diagnostic mode | First attempt count | After one further drain | Broadcast context |
| --- | --- | --- | --- |
| Stored | All | All | Scripted |
| Captured | All | All | Scripted |
| Detached | 1 | All | Outside |
| Detached, held through first check | 1 | All | Outside |
| Captured, followers given false | 1 | 1 | Scripted |

In each detached case the first attempt belonged to slot zero. The
followers still attempted on the scripted context after publication.
The defect in the candidate's simulated schedule concerns when work
becomes available to the queue. These data do not establish a lost
worker on the live listener.

## What each check observes

[RunSlots](../../../../../../../../src/csharp/Server.cs#L84-L104)
stores the launch task once. The [temporary variant](../variant.py)
adds an inline-capable first gate. It yields after releasing slot zero
and before publishing success to followers. [check.py](check.py)
adds ContinueOnCapturedContext only for the captured owner. The
[existing simulator](../../../../../../../../tests/server/simulation/listener.py)
substitutes the transport types. Its full schedules run separately
from the instrumented prefix. See also the [runtime await checks](../../../../../../../../verification/runtime_await/)
for what is checked without a caller's synchronization context.

[trace.py](trace.py) logs slot registration, aggregate ownership,
broadcast entry and scripted attempt identity. [LaunchLog](Context.cs.in)
records both thread and context equality with the launcher. The drain
marker is after the first assertion and after restoring the original
context. The broadcast marker is **before** SetResult. Its position
before the drain marker cannot tell whether posting finished before
the first capacity check. Only after the assertion does the test release
a held owner, wait for publication and drain again. Each process runs
one prefix. A failed first check still exits 1.

The false decision control actively releases followers with false.
The [separate stop checks](stop.py) also cover a genuinely missing
signal. They run [the earlier probe](../stop.py) with both owner
options. Across two and 128 slots, ordinary and graceful shutdown,
each correctly distinguished normal, wrong and missing decisions in
12 cases per build. The missing case checks for stranded followers
before releasing them for cleanup. This loopback probe uses no custom
context and supplies no timing evidence.

[Lean](Drain.lean) proves that posting and attempting conserve the
number of slots when each belongs to exactly one category. With an
empty local queue the count is complete exactly when no publications
remain pending and no worker is missing. Replay checks identities
separately and feeds both counts to Lean. The two observations only
partition attempts by when we saw them. A worker absent at both cuts
could still run later. [TLC](model/) checks two through five slots
and admits both a timely and a late detached publisher. The deliberate
loss of one follower violates eventual progress. The runtime false
decision control withholds permission from every follower.

[Mutation tests](test_context.py) reject a duplicate attempt despite
the same count, a follower substituted for slot zero during the hold,
the wrong context and a replaced verdict. An early detached publication
can pass the capacity check. That check alone cannot prove placement.

## Reproduce

Linux x86-64, SDK 11.0.101, runtime 11.0.1, runtime async enabled,
server GC configured, Lean 4.19.0 and the pinned TLC jar. Sources
at 2a436c53. Run from the repository root.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
p=tests.server.shutdown.slot_start.front.first_accept.followers.context
d=tests/server/shutdown/slot_start/front/first_accept/followers/context
python -B -m "$p.check" stored
python -B -m "$p.check" captured
python -B -m "$p.check" detached    # observed exit 1
python -B -m unittest "$p.test_context"
python -B -m "$p.model.check"
python -B -m "$p.replay" "$d/first.jsonl"
python -B -m "$p.replay" "$d/review.jsonl" --reverse
python tools/netns.py python -B -m "$p.stop"
out=$(mktemp -d)
python -B -m "$p.trace" > "$out/first.jsonl"
python -B -m "$p.trace" --reverse > "$out/review.jsonl"
```

Trace capture records each simulator exit. Both archived replays audit
the complete series and return 1 for the retained capacity failures.
The host denied network namespaces, so the stop checks ran serially
on exclusive ephemeral loopback ports. The other checks use no real
listener. No CI or production source changes.
