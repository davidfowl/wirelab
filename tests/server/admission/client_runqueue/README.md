# Was the client runnable while the server retired its slot?

[Issue #220](https://github.com/davidfowl/wirelab/issues/220) follows
[the CPython restore measurements](../resume_delay/). The client can
spend much longer than 30 ms returning from a requested sleep. We measured
how much runnable wait Linux charged to that same client thread.

## One decision with a lower bound

In [the first capture](results.jsonl), block 2, whole GETs with queue
samples, client 54 lost follow-up 18. Times in ms from the server idle
mark, rounded independently.

| Event | Time |
|---|---:|
| Python starts recording sleep | 3.85 |
| Restore bracket opens | 60.67 |
| Server logs candidate | 112.50 |
| Server logs retirement decision | 112.53 |
| Restore bracket closes | 126.94 |
| Client starts next send | 126.96 |

The thread used 0.035 ms of CPU in that 66.271 ms bracket. Linux
recorded 36.835 ms of runnable wait between the two counter reads.
At most 14.443 ms of bracket time remained after the candidate marker.
If those 36.835 ms occurred entirely inside the bracket, at least
22.392 ms fell before selection. The worker could have selected this
slot at any point between its two log samples. This cannot establish
what an earlier send would have achieved.

[Queue.lean](Queue.lean) proves the sharp interval for any cut. If
`pre` and `post` are the durations on its two sides, between
`max(0, wait − post)` and `min(wait, pre)` of the wait must precede the cut.
Every integer in that range fits the same total. The worker clock gives
us a range of possible cuts. `Queue.windowSharp` proves exactly which
amounts fit **some** cut in that range, even if one or both markers fall
outside the bracket. [Replay](summary.py) clips each worker marker to
the bracket and checks both endpoints. It then gives Lean the original
timestamps and the printed bounds so an error in clipping can fail
the check. It also checks the cut at 100 ms from Python
sleep start when that threshold falls inside the bracket. This differs
from verification to attempt and from 100 server idle ticks.

## What was measured?

Each capture pairs four blocks of whole and split GETs. Each combination
runs once with the existing restore bracket and once with the
[queue probe](helper.c), in balanced order. Each fresh instrumented .NET
listener serves 128 persistent clients with one initial GET and 40
follow-ups each. A separate waiter starts after a requested 200 ms.
The first follow-up has no sleep. Split writes include the next GET's
first byte during the pause, except on the final request. This gives
the server work to protect and changes the workload.

The probe opens the calling thread's Linux `/proc/thread-self/schedstat`
before sleeping. Two reads of the second field surround
`PyEval_RestoreThread`, inside the thread CPU and monotonic wall samples.
The delta is recorded runnable wait in ns. The reads cost time and the
second holds the interpreter lock. Kernel accounting may lag. The clocks
have different sampling windows. Neither the delta nor the remaining
wall time identifies time waiting for the lock. Replay reports oversized
deltas without forcing them to fit. A zero delta alone cannot establish
that accounting was enabled.

[Raw replay](report.py) checks every sleep, including trailing sleeps.
Compact records retain the preceding sleep for losses when available
and every slept follow-up whose verification-to-attempt pause reached
100 ms. Saved replay reserves 30 ms for each remaining successful
follow-up's sleep, including the last one. It rejects an impossible
schedule even when the retained sample itself fits. It cannot
reconstruct omitted intervals or recompute their percentiles. The worker
join and Lean order checks come from [receipt order](../receipt_order/).
The proofs trust the clocks, native helper, event identities and source
of the counter samples.

## A loss with no recorded runnable wait in the bracket

In [the repeat](repeat.jsonl), block 1, queue samples, client 18 lost
whole GET 8. The restore bracket lasted 4,877 ns and the two wait
counters were equal. The worker had already waited 90.961 ms before
the client verified the previous reply. Selection finished 28.256 ms
after verification, before the client returned from its requested sleep.
The next send began 30.388 ms after verification. Faster restoration
alone cannot move that attempt before the logged selection while
preserving the preceding events.

## Did the connections make progress?

**Both captures failed the original progress check.** All 32 waiters
received replies. Nine of 16 whole-GET launches lost at least one GET.
All 16 split launches completed. Of 26 EOFs, worker selection fell
between previous verification and the next attempt in 23, before
verification in one and after the attempt in two. A send attempt
cannot date delivery. All 12 losses with queue samples were in the
first group. Only three of those 12 required a positive amount of
bracket wait before selection under the containment assumption.

Each row covers four launches with 20,992 expected replies. CPU and
client-observed p99 reply times are medians of launch values in ms.
The split timer starts at the suffix.

| Capture | GET | Probe | Replies | EOF | Unattempted | Client CPU | Server CPU | p99 |
|---|---|---|---:|---:|---:|---:|---:|---:|
| First | Whole | Restore | 20,757 | 10 | 225 | 1,119 | 767 | 111.87 |
| First | Whole | Queue | 20,913 | 8 | 71 | 1,182 | 982 | 38.74 |
| First | Split | Restore | 20,992 | 0 | 0 | 1,006 | 814 | 16.63 |
| First | Split | Queue | 20,992 | 0 | 0 | 1,547 | 987 | 315.41 |
| Repeat | Whole | Restore | 20,904 | 4 | 84 | 1,070 | 778 | 28.69 |
| Repeat | Whole | Queue | 20,884 | 4 | 104 | 1,374 | 885 | 69.82 |
| Repeat | Split | Restore | 20,992 | 0 | 0 | 1,158 | 861 | 70.05 |
| Repeat | Split | Queue | 20,992 | 0 | 0 | 1,269 | 753 | 38.80 |

Among sleeps that crossed 100 ms inside the queue probe's restore
bracket, the following medians pool individual crossings. The last
column counts crossings where the bound forces some runnable wait
before the threshold. It does not imply the thread was runnable at
that instant.

| Capture | GET | Crossings | Wall ms | Thread CPU ms | Wait ms | Positive lower bound |
|---|---|---:|---:|---:|---:|---:|
| First | Whole | 249 | 131.979 | 0.466 | 46.076 | 98 |
| First | Split | 312 | 218.811 | 1.104 | 93.099 | 80 |
| Repeat | Whole | 628 | 85.726 | 0.195 | 32.634 | 122 |
| Repeat | Split | 493 | 80.856 | 0.084 | 30.498 | 310 |

Runs used source at `3bedd7d`, Linux 6.18.64, CPython 3.12.14,
.NET SDK 11.0.101, client CPU 2 and server CPU 4. Each capture used one
build per component. The rebuilt .NET binaries differed in digest
between captures. Both client helper hashes matched. The machine was
shared with a compiler build. Four launches in the first capture and
two in the repeat recorded cgroup throttling. The observer changes
client CPU and timing. These runs cannot isolate a scheduler cause
or justify changing the idle floor.

## Repeating with the updated server

The [integration run](integration.jsonl) at `7ab1e8b` includes the C#
writer changes from #215. It used the same tool versions and CPU
placement. One launch recorded throttling. All 16 waiters got replies.
Three of eight whole-GET launches failed. The eight split launches
completed. The table uses the same units and denominators as above.

| GET | Probe | Replies | EOF | Unattempted | Client CPU | Server CPU | p99 |
|---|---|---:|---:|---:|---:|---:|---:|
| Whole | Restore | 20,987 | 1 | 4 | 1,104 | 1,309 | 18.98 |
| Whole | Queue | 20,956 | 2 | 34 | 1,807 | 1,802 | 79.94 |
| Split | Restore | 20,992 | 0 | 0 | 2,172 | 2,190 | 253.66 |
| Split | Queue | 20,992 | 0 | 0 | 2,029 | 1,738 | 249.77 |

Client 23 lost whole GET 15. Linux charged 22.244 ms of runnable wait,
but **zero to 0.516 ms** of that wait could have preceded selection
under the containment assumption. Client 6 had two candidate events,
so the order stays unresolved. The third loss was in the restore arm
without queue readings. These observations leave the cause open.
The [busy-client requirement](https://github.com/davidfowl/wirelab/issues/4)
still fails at the original thresholds.

## Reproduce on Linux

Use GIL-enabled CPython with development headers, a C compiler, the
pinned .NET SDK and Lean. Run from the root. Each replay should exit 1
after verifying all 16 records. Expect four, five and three failed
launches respectively. Unit tests should pass.

```sh
source env.sh
m=tests.server.admission.client_runqueue
python -m unittest "$m.test_native" "$m.test_report"
python -m "$m.summary"
python -m "$m.summary" --saved tests/server/admission/client_runqueue/repeat.jsonl
python -m "$m.summary" --saved tests/server/admission/client_runqueue/integration.jsonl
```

For a fresh capture select two available CPUs and new output paths.
Use the repository port lock without the launcher if network namespaces
are unavailable, as on this host. The capture command records results.
The summary command runs the gate and returns nonzero on loss.

```sh
python tools/netns.py python -m "$m.run" --keep ../scratch/queue-new --cpus 2 4
python -m "$m.summary" --raw ../scratch/queue-new --save ../scratch/queue-new.jsonl
```
