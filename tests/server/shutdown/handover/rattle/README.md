# Can the replacement answer while Rattle finishes the first GET?

Yes, if the original client finishes its head before the old listener
closes admission. With [bounded preparation](../../../../../spec/ACTIVATION.md#preparing-an-inherited-rattle-listener)
all eight partial GETs got replies. Direct stop answered zero. The
replacement answered the queued GET on its original connection in all
16 trials. These are development runs on Linux loopback.

## What changed?

The [earlier replay](../../../../../bench/rollout/first_request/) still
reports a completed send without dispatch. A send cannot tell us
which process owns a connection or whether a worker admitted a head.
The [supervisor](run.py) now withholds a known part of the request.

1. Start two [native processes](../../../../../src/rattle/checks/activation.rs)
   with duplicates of one listener. Permit only A to accept. Send the
   first request without its final blank line.
2. Observe the accept queue empty. Allow 50 ms for the worker to park
   the fragment. Send a complete GET on another connection. Check that
   it stays queued through the acknowledgement from A.
3. Permit B to accept. Read its reply **before** attempting the final
   blank line on the first connection. Check both replies or closure
   and each process's total handler calls. No client reconnects.

The delay in step 2 helps schedule the trial. Queue depth alone cannot
establish the worker's exact position. The separate [barrier](transfer.py)
pauses A just after successful accept, before the room records any peer.
It waits for the keeper's decision. Counting the batch lets A answer
once. Removing that check lets A retire with no dispatch on that socket.
The [model](model/) checks this ordering and the later transfer of
a held peer to an available slot.

## What if the keeper is late?

The live expiry trial can pass even if a worker relies entirely on the
keeper to close admission. [Pause the keeper](late.py) on the condition
variable as soon as its monotonic clock shows zero time left. This
releases the admission lock. Only then send the blank line. Wait for
server EOF before signalling actual stop. With the ordinary head gate
the client sees no reply and the process reports zero handler calls.
Remove only the worker's deadline check and the same client receives
a complete 200 with one call. The probe controls the interleaving in a
disposable copy. It makes no assumption about when Linux runs a worker.

## Cost of the window

[Eight blocks](samples.jsonl) reversed the schedule order on alternate
blocks on a shared Linux x86-64 host with four CPUs of quota. The adapter
used a 10 s grace interval in both arms. The overlap cases had one
worker and one slot per child. The preparation limit was 5 s. The clock
starts just before the supervisor signals A. The table shows medians
and ranges. Both children were already running.

| Observation | Direct stop | Preparation |
| --- | ---: | ---: |
| A first GET | 0/8 | 8/8 |
| A reply, ms | None | 26.15 (1.34–41.50) |
| B reply, ms | 11.63 (0.62–72.58) | 18.50 (0.71–36.68) |
| A exit observed, ms | 113.06 (102.63–224.15) | 28.89 (3.33–44.87) |
| Both child lifetimes, CPU ms | 3.09 (2.21–33.85) | 3.14 (2.46–3.67) |
| A RSS before signal, KiB | 1368 (1364–1372) | 1368 (1368–1372) |
| B RSS after reply, KiB | 1374 (1368–1376) | 1372 (1372–1376) |

B's median reply took longer with preparation. The ranges overlap and
builds ran concurrently. A's exit includes the client's side of teardown.
RSS is a snapshot. These observations cannot establish peak memory,
allocation cost, speed under load or a maximum restart duration.

## What else did we check?

The [replay](replay.py) shares eleven schedule checks with
[Blood](../blood/). A won two of eight racing accepts and B won six.
A spare worker must leave clients arriving after preparation to B. Direct
stop, an unconfigured prepare, explicit stop, invalid setup, a silent
peer, a partial head at expiry and a pipelined successor check the
boundaries. Three further schedules cover native Rattle.

| Schedule | Required observation |
| --- | --- |
| repeat | Repeat preparation after 700 ms. Observe expiry at 1200 ms, allowing 1 ms early and 500 ms late. Renewing the budget would exceed this bound. |
| held-expiry | Hold an admitted handler through 150 ms preparation. Release it in grace and require its whole reply. The observer allows 1 ms early and 1000 ms late, as in the other 150 ms schedules. |
| tight | Occupy both slots with a handler and a partial head. Observe a third connection leave the queue. B answers a fourth while A still holds the third. Release A's handler. A must answer the third, then retire the incomplete head without dispatch. |

## Reproduce

Use the [native toolchain](../../../../../src/rattle/README.md) and
the pinned TLC jar. Run from the repository root.

```sh
export XDG_CACHE_HOME=${XDG_CACHE_HOME:-$HOME/.cache}
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :activation)
cmp src/rattle/bazel-bin/activation{,.verdict}
m=tests.server.shutdown.handover.rattle
python -B -m "$m.run" src/rattle/bazel-bin/activation --blocks 8 > ../scratch/handover.jsonl
python -B -m "$m.replay" ../scratch/handover.jsonl
python -B -m "$m.replay"
python -B tests/server/shutdown/handover/rattle/model/check.py
```

For the instrumented control use a fresh directory and the same Bazel
execution root and action graph. The helper checks the graph, rebuilds
the modified library and adapter and compares each executable to its verdict.

```sh
work=$(mktemp -d ../scratch/handover.XXXXXX)
base=$(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch info execution_root)
python -B -c 'import json,runpy; p=runpy.run_path("evidence/check-rattle-plan.py"); print(json.dumps(p["query"](p["PROJECT"])))' > "$work/graph"
python -B -m "$m.transfer" "$work" --base "$base" --graph "$work/graph"
python -B -m "$m.transfer" "$work"
python -B -m "$m.late" --base "$base" --graph "$work/graph"
```

Native checking covers the existing contracts that reach these targets.
Neither the compiler verdict nor the bounded model proves the host's
descriptor handling, scheduling, clocks, or refinement of all interleavings.
