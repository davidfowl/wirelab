# Can the last idle worker stay available while unused blocks are released?

Test the [staged fixed allocation](../../buffer_trial/) against the same
allocation plus the [guard](../../keep_one/). Use ordinary adapters in
both arms. Keep the original fixed and mixed checks, the 10% growth
rule, the peak plan, ordered successors and every independent client.
A lower final RSS is insufficient if the growth or progress check fails.
Do not grant a cleanup opportunity on an interrupt alone. Require one
worker to stay counted at the instant of a cleanup claim. A counted
worker may already be waking for another event.

Start with three cold periods for each framing in both orders. Eight
4 MiB uploads rotate their connections between waves. Track the wait to
begin each GET separately from its exchange. Check the original short
mixed and fixed cases and tiny reuse/reconnect controls separately.
No forced settlement, listener barrier or change to admission.

## A smaller footprint can still grow too quickly

**Keep the listener unchanged.** Guarded cleanup left 2.2–4.3 MiB
after the last rotating burst. It passed the first pair and missed
both [independent repeats](reverse/). The mixed peak also exceeded
the original limit by 3,356 and 11,768 KiB. Releasing blocks when
idle cannot by itself cap the peaks while work is arriving.

| [First](forward/) then [reverse](reverse/) | Quiet KiB across periods | Peak KiB | CPU µs/op | Tail GET dispatch + exchange ms | Worst exchange ms |
| --- | --- | ---: | ---: | ---: | ---: |
| Fixed staged | 32,300 → 37,356 → 37,568 | 37,568 | 4,429 | 242.204 + 74.216 | 144.26 |
| Fixed guarded | 2,300 → 2,260 → 2,272 | 38,504 | 2,797 | 83.776 + 7.277 | 9.68 |
| Chunked staged | 32,940 → 44,196 → 56,712 | 56,712 | 3,230 | 106.506 + 12.444 | 14.82 |
| Chunked guarded | 2,496 → 2,364 → 2,612 | 49,496 | 4,493 | 119.620 + 10.655 | 17.48 |
| Fixed guarded | 2,292 → 2,224 → **4,356** | 40,664 | 3,084 | 79.796 + 15.490 | 15.88 |
| Fixed staged | 28,492 → 37,264 → 37,540 | 37,540 | 2,636 | 69.886 + 14.613 | 14.80 |
| Chunked guarded | 2,432 → 2,460 → **2,704** | 37,064 | 2,223 | 51.037 + 4.941 | 16.99 |
| Chunked staged | 40,124 → 49,092 → 57,060 | 57,060 | 2,979 | 64.167 + 3.713 | 30.40 |

Each process completed 324 operations, including 180 independent GETs.
All 72 waves restored 32 MiB. No errors, cuts, resets or refusals.
Process CPU per operation includes cleanup. The tail columns separate
the delay before the client call from the time to its verified reply.
The worst exchange can belong to a different GET. Reviewer `refill_check`
reproduced from a separate c372bb46 archive on the same host using
the same two binaries. CPU moved in opposite directions across orders.

The [original short comparison](short/) included the separate fixed
credit-pressure case. Both guarded starts missed growth at 12.1% and
13.0%. Staged missed once at 40.5% and passed once at 4.2%. Each
completed 144 replies with 24 expected refusals. In the mixed case the
guarded peaks were 70,628 and 79,040 KiB against 67,272 KiB, and
growth was 90.4% and 58.6%. Staged peaks reached 88,504 and 92,260
KiB. Both also missed growth. Mixed CPU per success was 302 and 330
µs guarded against 283 and 337 µs staged. These timed workloads
completed different amounts of work. Keep the per-period cuts,
resets and refusals in [samples](short/samples.csv). All eight tiny
reuse and reconnect starts passed with 320 verified replies apiece.

## Connect the guard to native behavior

[room.patch](room.patch) is the result of applying
[idle.patch](../../idle_return/idle.patch) then
[guard.patch](../../keep_one/guard.patch) to c372bb46. At timeout
a worker atomically subtracts one only if the count exceeds one.
Success leaves the poll loop for cleanup and skips the normal
subtraction. Failure keeps the worker counted through an indefinite
wait. Serving another guest rearms the timer. The [one-worker trace](controls/waits.jsonl)
shows two expirations with no unmap. With two workers one 4,608 KiB
unmap followed expiry. Quiet stop took 129 ms. [Four credit controls](controls/guard-credit.jsonl)
covered both arrival orders with one and four workers.

[Guard.lean](../../keep_one/Guard.lean) proves conservation for the
atomic cleanup step. The two-worker [TLC model](../../idle_return/model/)
retains both counterexamples. Unconditional timeout can remove both
waiters. A guarded worker may skip cleanup. Neither model guarantees
OS reclamation, eventual cleanup, scheduling latency or a 64-worker
RSS limit. The two-worker trace cannot tell which of the 64 workers
returned pages in a later trial.

## Repeat

Use the [build recipe](../#reproduce) and variables there.
The three trial commands each print results and return 1 on the
archive. The credit and readiness control passes.

```bash
g="$p/guard"
base=bench.soak.rattle.worker_recovery
lean -DwarningAsError=true "$g/../../keep_one/Guard.lean"
lean -DwarningAsError=true "$g/../../buffer_trial/Stage.lean"
python -B -m "$base.idle_return.model.check"
python -B -m unittest "$base.keep_one.test_guard" "$m.guard.test_trial"
python -B -m "$m.guard.control" "$g/controls"
python -B -m "$m.guard.trial" "$g/forward"
python -B -m "$m.guard.trial" "$g/reverse" --reverse
python -B -m "$m.guard.trial" "$g/short" --short
```

For new captures pass a fresh output folder and `--builds "$out"` to
each trial or `--build "$out/guard"` to the control. Use the same
serial isolation and CPU placement as the parent. Check fresh
verdicts before specifying different `--hashes STAGE_SHA GUARD_SHA`
or `--digest GUARD_SHA`. The guard uses the same fixed allocation
as the plain arm. No marked adapter runs here.
