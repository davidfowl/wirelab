# Does capturing the owner help the first queued reply?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) · [Launch checks](../)

## Expected behavior before capture

Keep the local [listener ownership policy](../../../../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready).
Register all 128 workers, own their aggregate and commit once before
accepting. Require every queued GET to reach the handler and receive
the exact 200 response, Date, length, two body octets and EOF under
the existing driver (RFC 9112 §6.3). The handler and retry timer
must stay off the launcher's stack.

Compare the stored launch task with the [temporary split](../../variant.py)
using ForceYielding and ContinueOnCapturedContext for the owner. The
first worker can take a socket before the broadcast. An earlier accept
need not mean an earlier complete reply. This console host normally
has no caller synchronization context. Check that assumption at launch.
No speedup follows from the earlier custom-context simulator pass.

Keep the [matched driver](../../reader/wait/), its process rotations,
one and 128 queued GETs, overlapping and separate CPU masks, ordinary
and already waiting readers, five warmups and 25 measured launches per
queue per process. Compare each candidate median to both stored runs
in its block. Both gaps must strictly exceed the controls' spread.
Keep the original per-metric decisions. Also count blocks with an
earlier complete front reply and classify last handler entry in those
same blocks. An unclear last-handler result cannot establish absence
of regression. Inspect p95, server CPU and allocation, client CPU and
runnable wait separately. Preserve infeasible clock observations.
Keep the current launch unless progress repeats across placements
without sacrificing ownership or the last handler. No sustained runs.

## Independent repeat plan

The first driver records a label from the generated console source
and hashes both binaries. Reviewer independent_wave observed that
consistent substitution of a different library with matching fields
could pass those checks. Keep that series. For the repeat use a
shared constant in the library for the actual ConfigureAwait argument
and read it through a nonconstant property from the loaded library
after each measured loop. Require 5 (ForceYielding plus capture) on
the split arm and 0 on the stored arm. A detached owner uses 4.
Check that the same labelled driver rejects that substitution. Use
the same client order and masks. Keep the two series separate.

## Decision

**Keep the stored launch.** With 128 queued GETs the candidate
accepted the front connection earlier in 34 of 48 comparisons. In
33 of those 34 the interval from accept to handler grew. Complete
front replies improved in four comparisons, regressed in eleven and
were unclear in 33. Only three blocks improved both the reply and
last dispatch. In the first series the joint improvement used the
waiting reader on separate CPUs. In the repeat both joint improvements
used overlapping CPUs. Neither placement reproduced the first result.

Each cell counts **earlier / later / unclear** in 12 matched blocks,
six per CPU placement. Compare process medians except for the last
column, which compares the 24th of 25 replies by elapsed time in
each process. These short samples give a noisy estimate of the tail.

| Full queue | Front accept | Accept to front handler | Front reply | Last handler | Front reply p95 |
| --- | --- | --- | --- | --- | --- |
| [Initial](labelled.jsonl.xz), ordinary | 8 / 0 / 4 | 0 / 12 / 0 | 0 / 3 / 9 | 1 / 5 / 6 | 0 / 4 / 8 |
| Initial, waiting | 8 / 0 / 4 | 0 / 12 / 0 | 1 / 2 / 9 | 2 / 3 / 7 | 3 / 3 / 6 |
| [Repeat](review.jsonl.xz), ordinary | 10 / 0 / 2 | 0 / 11 / 1 | 1 / 5 / 6 | 2 / 5 / 5 | 0 / 8 / 4 |
| Repeat, waiting | 8 / 0 / 4 | 0 / 12 / 0 | 2 / 1 / 9 | 2 / 2 / 8 | 1 / 4 / 7 |

With one GET the reply counts were 1 / 3 / 8 for both initial
readers, then 3 / 3 / 6 ordinary and 1 / 5 / 6 waiting. A launch
still registered all 128 slots.

## Where did the time go?

For the full queue, each pair below is stored → candidate, in µs.
Take each interval on one request before computing process medians
and then their median. The columns need not add up.

| Series and reader | Launch to accept | Accept to session | Session to handler | Front reply | Last handler |
| --- | ---: | ---: | ---: | ---: | ---: |
| Initial ordinary | 254 → 174 | 8 → 84 | 56 → 58 | 459 → 605 | 6,724 → 7,111 |
| Initial waiting | 250 → 166 | 8 → 78 | 55 → 60 | 478 → 496 | 6,263 → 6,723 |
| Repeat ordinary | 275 → 171 | 9 → 77 | 59 → 61 | 528 → 753 | 6,964 → 7,812 |
| Repeat waiting | 291 → 190 | 9 → 90 | 59 → 61 | 613 → 574 | 7,754 → 6,759 |

The [slot clocks](../../../../variants.py) put most of the additional
server delay before entering RunAsync. This interval includes the
first worker's yield, scheduling and other setup. An earlier accept
cannot by itself predict an earlier response. The owner yield and worker
yield are separate. The host checked for a null synchronization context
and the default scheduler before each launch. This comparison measures
the whole split design. It cannot isolate the capture flag or describe
dispatch under a custom context.

## Process costs

Median of process totals divided by 25 launches. Allocation measures
managed bytes across the server process including the probe. Live
memory and retained capacity were not measured. Client CPU includes
the helper in waiting mode. Comparisons in [report.py](report.py)
use the original control spread, including when the median changes
direction across runs.

| Series | Queued | Reader | Server CPU ms | Allocated KiB | Client CPU ms |
| --- | ---: | --- | ---: | ---: | ---: |
| Initial | 1 | ordinary | 1.88 → 2.31 | 191 → 250 | 0.47 → 0.47 |
| Initial | 1 | waiting | 2.13 → 2.36 | 204 → 248 | 0.73 → 0.76 |
| Repeat | 1 | ordinary | 2.60 → 2.49 | 219 → 238 | 0.61 → 0.55 |
| Repeat | 1 | waiting | 2.40 → 3.72 | 213 → 248 | 0.82 → 1.21 |
| Initial | 128 | ordinary | 19.56 → 22.95 | 2,243 → 2,245 | 7.24 → 7.41 |
| Initial | 128 | waiting | 19.83 → 19.78 | 2,250 → 2,256 | 7.54 → 7.35 |
| Repeat | 128 | ordinary | 25.20 → 26.89 | 2,248 → 2,245 | 8.41 → 8.80 |
| Repeat | 128 | waiting | 26.51 → 22.21 | 2,252 → 2,242 | 10.03 → 9.12 |

On overlapping CPUs the ordinary receive marker came after write
resumption on 50 and 44 full-queue launches respectively. The other
placements and all waiting runs had zero such observations. The
[reader model](../../reader/wait/model/) explains why neither marker
identifies when bytes arrived. Linux scheduler CPU plus runnable wait
exceeded the surrounding interval on 1,654 of 3,600 launches initially
and 1,570 of 3,600 on repeat. Substituting the direct thread CPU clock
gave zero infeasible sums in both. Keep both clocks. Treat no infeasible
sum as attributable time.

## Checks and limits

[Capture](capture.py) uses [the stored task](../../../../../../../../../src/csharp/Server.cs#L92-L104)
in both arms. Only the candidate adds a first gate, worker deferral
and deferred follower publication. The publication return mark in that
build covers the first signal. The broadcast end marks the second
signal and says nothing about the time every slot ran.

The first build attempt stopped before measurement because the existing
handoff probe had already inserted Marks.Start. The corrected hook
checks the context before that combined stamp. The first series used
the label-only driver. Reviewer native_build independently rebuilt
[73a659c6](https://github.com/davidfowl/wirelab/commit/73a659c6857b5471e8c5daf5eb3614d811ce96d4)
and captured the repeat. All 48 candidate rows reported 5 and all 96
stored rows reported 0. [Changing the compiled option](identity.py)
to 4 kept the driver label and failed the added check at both queue
sizes. [Tests](test_timing.py) retain a blind spot. A consistently
substituted digest with the same options still passes. Neither series
authenticates the whole binary.

Replay retains the [handler](../../Front.lean), [reader](../../reader/Window.lean)
and [strict comparison](../../../Compare.lean) checks. The latter also
checks accept-to-handler and p95 decisions from integer nanosecond
triples. [The launch model](../model/) covers registration's aftermath
on a scripted context. No model proves an elapsed-time bound. This
experiment concerns .NET task scheduling. No Rattle or Blood listener
uses that runtime.

## Reproduce

From the repository root on Linux x86-64, use .NET SDK 11.0.101,
runtime 11.0.1, server GC, Lean 4.19.0 and the pinned TLC jar.
The listener used CPUs 0–1. Client masks were 0–1 and 2–3.
Some offline checks shared the four-CPU quota on CPU 4. Each series
checked 232,200 measured replies plus warmups across 72 processes.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
m=tests.server.shutdown.slot_start.front.first_accept.followers
p=$m.context.timing
python -B -m unittest "$p.test_timing" "$m.context.test_context" "$m.reader.wait.test_wait"
python -B -m "$p.report"
python -B -m "$m.context.model.check"
python -B -m "$m.reader.wait.model.check"
out=$(mktemp -d)
python tools/netns.py python -B -m "$p.identity"
python tools/netns.py python -B -u -m "$p.capture" --labelled > "$out/labelled.jsonl"
python tools/netns.py python -B -u -m "$p.capture" > "$out/review.jsonl"
for name in labelled review; do
    python -B -m "$m.reader.wait.replay" "$out/$name.jsonl"
done
```

The host denied namespaces. All live trials ran serially on exclusive
ephemeral loopback ports. The archived files use lossless xz compression.
Neither timing series changes the shipping listener or sets a release
budget. The next comparison should isolate the work between the first
accept and session entry while keeping the handler and retry timer off
the launcher's stack.
