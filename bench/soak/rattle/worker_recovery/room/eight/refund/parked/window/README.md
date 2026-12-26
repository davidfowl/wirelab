# Does a parked upload need room for its next read?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Credit checks](../)

## Expected behavior before capture

Keep the [local charging policy](../#expected-behavior-before-capture)
and the same two partial uploads. Preserve one grant per upload,
decoded bytes (RFC 9112 §§6.3 and 7.1), checksums, refusal, ordered
successors and shutdown. The worker may change when an upload resumes.
The decoded length and vector capacity at the end of a parked visit
must be the starting length and capacity on the next visit. Only the
current worker may change the vector.

In two temporary copies, observe the worker, length and capacity around
each collection visit and the worker returning from the synchronous
handler. Compare the existing resize before a direct read with moving
it inside the read callback. A skipped callback should no longer grow
the vector for that read. A callback that waits and times out may
still grow it. Check the 8,192-byte pause in each framing on one
worker and four. Keep the 10% quiet RSS growth check, both existing
peak plans, two-second GET bound and every failure in the separate
finite memory regression. No sustained qualification.

## Additional control after the first capture

All four immediate four-worker cases finished without a park. Two spare
workers could handle the probes. To exercise handoff with those slots,
hold the two prefixes for an extra 150 ms after the refusal and its
credit check. This exceeds the initial 100 ms patience in phase.rs
but keeps the original two-second body timeout. Expect both uploads
to park. A new visit may still run on the original worker. Use the
trace to check this, rather than assuming a sleep proves migration.
Retain both schedules separately.

## What changed during a park

The smaller buffer helped only when the worker could skip the read.
In [request_body.rs](../../../../../../../../../src/rattle/src/request_body.rs),
`Cursor::step_direct` normally grows the body before asking the source
for input. After the first 8,192 bytes, an additional 16,384 slots
can be requested for a fixed body. [The candidate](defer.patch) moves
the resize into the callback for both Phase and Intake. Retries keep
the same end offset. Both versions truncate to the old length plus the
reported count, or the old length on error.

[Intake](../../../../../../../../../src/rattle/src/room.rs) can park
before the callback when no worker is available. It can also try a
read, encounter WouldBlock and park after waiting. In that case
both versions may have grown. In Phase the timeout can now be armed
before allocation. Equal read results do not imply equal timing.

| At an 8,192-byte parked prefix | Early capacity in bytes | Deferred capacity in bytes |
| --- | ---: | ---: |
| One worker, fixed | 24,576 | 8,192 |
| One worker, chunked | 32,740 | 16,370 |
| Four workers, extra pause, fixed | 24,576 | 24,576 |
| Four workers, extra pause, chunked | 32,740 | 32,740 |

Both [first](first.jsonl) and [reverse](review.jsonl) runs had no
parks with four workers under the immediate schedule. With the extra
pause, workers changed between consecutive visits six times in the
[first run](first-wait.jsonl) and nine in the [repeat](review-wait.jsonl).
All 24 trials passed the [credit checks](../), including 100 Continue,
503 and EOF at zero credit, decoded lengths and checksums, same-socket
successors, full credit restoration and shutdown. The earlier
cross-language checks still cover Blood and C#. Only Rattle has this
particular collector patch.

[Tracing](visits.patch) runs for the 4,259,840-byte credit budget.
Each visit records charge, worker, starting length and capacity, ending
length and capacity and a completion bit. The two charges uniquely
identify uploads here. The return record follows the synchronous
handler, which keeps no body, and precedes guard release. The next
request observes the refund. These observations cannot locate an
allocation or free, identify a pointer, count callbacks or exclude
timing effects from synchronous logging.

## Does the process recover?

**Keep the patch experimental.** The [finite overlap test](../../interval/)
uses eight workers and 32 MiB of credit. The trace code remains compiled
but emits no visits at that budget. Each fresh process served 324 checked
replies over three periods of three waves. All 2,592 replies passed.
Each of the four captures exited 1. Seven starts exceeded 10% quiet RSS
growth, including three of four deferred starts. The only passing start
grew 24.3% on repeat. The early fixed repeat also exceeded the smaller
peak plan by 608 KiB. No start exceeded the 64 MiB allowance or the
two-second GET limit.

| Series and framing | Quiet growth | Peak / smaller plan KiB | Server µs/reply | Highest period GET p99 ms | Driver ms | Queued ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [First early](first-early/) fixed | 20.4% | 26,604 / 38,064 | 2,276 | 6.79 | 285.8 | 21.2 |
| First early chunked | 25.4% | 32,884 / 38,068 | 4,677 | 7.24 | 708.9 | 35.9 |
| [First deferred](first-defer/) chunked | 10.6% | 29,824 / 38,064 | 3,901 | 7.53 | 479.5 | 6.2 |
| First deferred fixed | 8.3% | 29,412 / 38,068 | 4,009 | 7.39 | 490.8 | 29.7 |
| [Repeat deferred](review-defer/) fixed | 24.3% | 26,692 / 38,068 | 2,309 | 24.60 | 299.6 | 30.3 |
| Repeat deferred chunked | 22.4% | 30,844 / 38,068 | 3,750 | 6.91 | 604.6 | 6.4 |
| [Repeat early](review-early/) chunked | 26.6% | 26,860 / 38,060 | 3,122 | 7.33 | 408.5 | 26.7 |
| Repeat early fixed | 46.8% | 38,676 / 38,068 | 5,665 | 7.39 | 771.4 | 13.3 |

Server CPU per reply uses process time. The last two columns sum
client driver execution and runnable wait separately. The samples
cannot establish allocator behavior, sustained recovery or a speedup.

## Evidence and reproduction

[Lean](Window.lean) proves prefix preservation and the resulting bytes
for the same outcome, a write confined to the suffix, valid counts,
successful allocation and natural arithmetic. The capacity bound
assumes truncation retains space. The [two-worker TLA+ model](model/)
covers a finite prefix. TLC visited 33 distinct states and reproduced
five counterexamples, including growth despite deferral, migration,
copying and shrinking. Neither proof establishes a memory bound on RSS.

[Replay](replay.py) checks the earlier Lean credit projection, binary
digests, handoffs, handler returns and memory records. A successful
replay preserves failed measurements. [Mutations](test_window.py)
break a transfer, remove a visit or return, complete early, change
the return worker or mix binaries. Changing a suspending worker to
another valid index passes because the log has no independent witness.
A separate offline Rust compatibility check in temporary copies covered
skipped and expired reads, interrupted retries, WouldBlock, EOF and
a late result on each arm. Its dummy queue descriptor exercised no
listener. The wire results above used the native binaries.

From the repository root with the pinned Lean and TLC_JAR, run

```sh
base=bench.soak.rattle.worker_recovery.room.eight.refund
p=$base.parked.window
lean -DwarningAsError=true "${p//.//}/Window.lean"
python -B -m "$p.model.check"
python -B -m "$p.replay"
python -B -m unittest "$p.test_window"
```

Use two disposable trees at a9da11bf. Apply visits.patch from this
directory to each with git apply, then defer.patch to the second.
Follow the [native build](../../interval/#reproduce) with Rattle
3237c149. We checked the graph, reused the standard library and eight
unchanged dependencies and ran fresh library and adapter actions.
Temporary storage filled during typing on deferred and adapter theorem
checking on early. We cleared completed theorem caches, compared the
sources to fresh patched copies and resumed serially. Both completed
through native verdict and publication. A clean bootstrap remains
under #11. Check each executable against its verdict before and after
capture. The independent repeat used a fresh harness at a6653c00 and
the same two binaries. Linux x86-64 had four CPUs of quota. Network
namespaces were unavailable so the trials ran serially on exclusive
ephemeral loopback ports.

For new captures set early and defer to the two adapter paths. Keep
new observations separate from the pinned captures.

```sh
out=$(mktemp -d)
python tools/netns.py python -B -m "$p.capture" "$early" "$defer" > "$out/first.jsonl"
python tools/netns.py python -B -m "$p.capture" "$early" "$defer" --wait > "$out/first-wait.jsonl"
for arm in early defer; do
    exe=${!arm}
    pin=$(sha256sum "$exe" | cut -d' ' -f1)
    order=()
    if [ "$arm" = defer ]; then order=(--reverse); fi
    status=0
    python tools/netns.py python -B -m "$base.interval.listener" "$out/first-$arm" \
        --capture "$exe" --sha256 "$pin" "${order[@]}" || status=$?
    echo "$status" > "$out/first-$arm.status"
done
```

For the repeat use review in place of first, add --reverse to both
visit captures, run defer before early and reverse only the early
listener. Leave sustained runs to overnight CI under #9.
