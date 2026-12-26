# What changes when the client is waiting before launch?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) · [Reader clocks](../)

## Expected behavior before capture

Keep the local ownership rule from #233. Register all 128 slots before
publication. Reuse both [listener builds](../../variant.py) unchanged.
A complete front reply means the exact status, Date, length and two
octets, with the same checks on every follower and EOF (RFC 9112 §6.3).

Compare the original order, which sends the launch signal before
calling receive, with a helper that sends it only after the front
reader enters its blocking receive and Linux reports it sleeping.
Keep one and 128 prequeued GETs, the original masks, five warmups and
25 measured launches in every process per queue. Alternate which
reader runs first. Time server launch, acceptance and dispatch
separately from observing a complete reply. Keep the same two-control
spread test for the experimental owner yield.

Expect zero late receive entries with the waiting reader. This can
remove a late entry as a cause of delay. The reader can still wait
for CPU after a reply arrives. Charge the helper to the client.
Require the helper observation on every waiting launch. Keep the
original direct thread and scheduler checks, including infeasible
counter sums and prior failures. A fast first accept alone does
not justify a listener change.

## Did waiting change the result?

**Keep the current gate.** In the [matched capture](matched.jsonl),
the waiting reader eliminated late receive entries. It still gave
the candidate only two clear improvements in complete front replies
with a full queue. Each comparison uses one experimental owner yield
and two runs of the same shipping control. Count a change
only if both gaps exceed the spread between those two controls.

| 128 queued | Candidate earlier | Later | Unclear |
| --- | ---: | ---: | ---: |
| Ordinary reader, accept | 6 | 1 | 5 |
| Ordinary reader, front reply | 1 | 4 | 7 |
| Ordinary reader, last handler | 1 | 1 | 10 |
| Waiting reader, accept | 8 | 0 | 4 |
| Waiting reader, front reply | 2 | 2 | 8 |
| Waiting reader, last handler | 3 | 2 | 7 |

With just one GET, the complete front reply improved in three of
twelve ordinary comparisons and one of twelve waiting comparisons.
The candidate regressed in two and five respectively. Retain the
[earlier results](../), including zero full-queue wins in 24 comparisons.

With 128 GETs and shared CPUs, 45 of 450 ordinary receive markers came
after write resumption. No waiting marker did. On separate CPUs both
orders had zero. Across all 1,800 waiting launches, the median time
from finishing the sleep and syscall checks to listener launch was
84.4 µs. Client process CPU includes the helper. Median client CPU
per full launch rose from 9.63 to 10.29 ms on shared CPUs and 10.78
to 11.80 ms on separate CPUs.

The [reader bounds](../Window.lean) still matter. On full queues,
schedstat execution plus wait exceeded the enclosing window in 584
of 900 ordinary and 510 of 900 waiting launches. All sums using
direct thread CPU fit. Under additive accounting some runnable wait
must fall between server write start and client receipt in 143
ordinary and 125 waiting launches. Only one of each was on separate
CPUs. Waiting for a socket before launch cannot guarantee a CPU when
the response arrives.

## What is observed?

[Capture](capture.py) holds the armed line in the waiting order.
The original armed timestamp marks client preparation. A helper
checks the reader's Linux state and then reads the syscall number.
It releases the line only after seeing sleep and recvfrom (45 on
Linux x86-64). It unblocks the reader on error and fails the exchange.
The host waits for this line before recording launch. The reader
uses the existing MSG_WAITALL, wire and EOF checks. Only that reader
thread reads the front socket. The helper shares the client's mask.

The observations are separate. They cannot identify an FD, certify
uninterrupted sleep or time packet delivery. Assume the only receive
between signalling the helper and listener launch is the front read.
The [model](model/) shows why a Python marker or an unrelated sleep
alone is insufficient. Replay also invokes the existing Lean checks for
handler order, reader intervals and the two-control classification.

Reviewer native_build replayed the capture from a separate archive
of [3c8db67c](https://github.com/davidfowl/wirelab/commit/3c8db67c).
Changing the opening scheduler slice count from 1,168 to 1,087 after
an ordinary closing count of 1,088 still passed that revision. The
[tests](test_wait.py) now require all four counters to be monotonic
across reader orders too. A plausible interior timestamp edit can
still pass. Hashes check continuity within this capture. They cannot
authenticate arbitrary relabelling of both builds.

## Reproduce

From the root use Linux x86-64 with CPUs 0–3, .NET SDK 11.0.101,
Python 3.12, Lean 4.19 and the pinned TLC jar. Both Release probes
used the same .NET sources from 95e1c675. The helper ran in the same
process as the ordinary reader. The host denied namespaces. We used
exclusive ephemeral loopback ports. Other offline checks ran on CPU 4
under a shared four-CPU quota. The reviewer did no live repeat.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
p=tests.server.shutdown.slot_start.front.first_accept.followers.reader.wait
d=tests/server/shutdown/slot_start/front/first_accept/followers/reader/wait
python -B -m unittest "$p.test_wait"
python -B -m "$p.model.check"
python -B -m "$p.replay" "$d/matched.jsonl"
python tools/netns.py python -B -u -m "$p.capture" > /tmp/matched.jsonl
python -B -m "$p.replay" /tmp/matched.jsonl
```

The 72 listener processes completed 3,600 measured launches and
232,200 measured replies. Warmups are additional. No shipping listener
or CI changes. This comparison cannot set a startup budget.
