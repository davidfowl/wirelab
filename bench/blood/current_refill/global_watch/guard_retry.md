# What if the first worker invited to take the watch is delayed?

Local #303 policy under RFC 9112 §§9.3.2 and 9.6. Keep reply order,
protect the incomplete head and verify reuse of both connections.
On the [fixed host](current_main.md) and the [quiet host](idle_guard.md),
hold a worker for 200 ms when it returns a watch for a cheap split
continuation. Hold the first worker receiving Look for 200 ms
before it can take the watch. Start a second GET on another established
socket after observing that receiver. With spare workers, prompt
scheduling and no competing arrival, expect the second verified reply
before either worker resumes. Require the stamps to show the guard
offered the published watch, took it after another eligible tick,
republished and another worker acquired that same watch.

As a control delay only eligibility on the already offered stamp to
500 ms. Expect the second socket to miss progress during the hold.
Keep the original one-second admission and no-loss checks separate.

The first quiet launch never reached the hold. Keep the original
attempt and its failing replay. The moving handler-cost estimate
can choose the slow path. The marks do not identify its value.
In a separate diagnostic force quick only on the split continuation
after its first reply. Run both watchdog variants and delayed controls
in both orders and keep these outcomes separate from natural decisions.

## A second notification covered the stall

With one shared listener, eight workers and eight places, the
[controlled run](guard-retry-forced.jsonl) and the [independent
reverse](guard-retry-forced-reverse.jsonl) both recovered while the
two workers were held. Delaying the retry alone made the second
client wait until the continuation resumed in all four controls.
All 48 replies checked including reuse on both sockets. The fixed
budgets were unchanged. This schedule needs a spare worker and is
specific to the Blood listener.

| Host | Publication to retry | Receiver hold to send | Send to verified | Delayed send to verified |
| --- | --- | --- | --- | --- |
| Fixed | 2.539 | 0.927 | 0.552 | 198.415 |
| Quiet | 2.397 | 0.053 | 1.404 | 199.241 |
| Quiet reverse | 13.451 | 8.363 | 4.869 | 199.521 |
| Fixed reverse | 2.352 | 0.362 | 1.136 | 199.368 |

Times in ms on CPUs 0 and 1. The first three columns are the
normal retry path. The last column comes from separate launches.
The retry mark uses the guard's eligibility sample. Hold to send
includes the client observing the mark. Exchange times include
client scheduling and verification. In the reverse quiet run a
worker acquired the republished watch **1.124 ms before** the second
client attempted its GET. The watchdog can restore coverage without
a new arrival. Neither the two-tick minimum nor the poll timeout
sets an upper bound on scheduling delay.

With natural cost decisions the [first order](guard-retry.jsonl)
missed the hold on quiet and the [reverse](guard-retry-reverse.jsonl)
missed it on fixed and quiet-late. Both replays exit 1. These three
setups stopped before sending the peer GET. The other two normal
cases verified during the hold and all three completed delayed
controls verified after the continuation resumed. Keep these
separate from the forced decision. No inference about how often
a normal server needs this path follows.

## From implementation to checks

The [instrumented build](guard_retry.py) tags the linear watch
with the stamp passed to set_aside. A successful offer_watch
changes the atomic stamp and leaves that tag intact. On the next
eligible visit with the same offered stamp, guard_open skips
offer_watch and attempts take_up. A successful take with a spare
worker goes through keep_for_workers, sets the watch aside again
and sends Look. The [replay](retry_peer.py) requires matching
publication, offer, retry and acquisition stamps and a Look receipt
between republication and acquisition. It uses captured clocks
because another thread can log before the guard writes its line.
This assumes distinct publication times, one watch, a shared
monotonic clock and no competing work. The marks identify neither
worker IDs nor unique channel message IDs. They cannot prove which
worker wrote a response.

[Lean](GuardRetry.lean) checks both eligibility intervals on all
six successful retry triples and proves their sum is at least
2 ms. It assumes no u64 overflow. [TLC](GuardRetry.tla) explores
22 distinct states for two waiting workers, two prompt guard ticks,
successful sends and a held first receiver. Delaying eligibility
to 500 ms or omitting the second Look leaves the watch aside at
the checkpoint. This bounded schedule ends at acquisition. It
does not model shutdown, arbitrary execution delays or HTTP service.

The [Vigil rule](../../../../spec/vigil/refill_edge.vigil) checks
peer progress during the overlap of both holds. The eight controlled
records are judged in nanoseconds, including four expected violations.
It cannot see internal ownership. The earlier coarse recording
still hides a violation and must fail judgment. The first suite
run caught a stale expectation for Vigil's wording. Updated the
exact failure line to the current verdict and kept the same
millisecond trace, unit and failing exit code.

## Repeat

Use the [idle guard setup](idle_guard.md#repeat), a fresh directory
and the same exclusive timing lock. For the natural arm omit
--force throughout. Rebuild in a separate directory for the other
order, adding --reverse to retry_peer only. rattle_watches rebuilt
all eight binaries and collected both reverse orders. blood_hot
supplied the Lean checks and admission_model the TLC model.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.guard_retry" "$out/fixed" --force --fixed
python -B -m "$m.guard_retry" "$out/quiet" --force
python -B -m "$m.guard_retry" "$out/quiet-late" --force --late
python -B -m "$m.guard_retry" "$out/fixed-late" --force --fixed --late
taskset -c 0,1 python -B -m "$m.retry_peer" "$out/result.jsonl" --force --capture "$out" --trace "$out/retry.trace"
```

The offline checks require Blood, Lean, TLC and Vigil.

```bash
"$VIGIL" check spec/vigil/refill_edge.vigil
"$VIGIL" mutants spec/vigil/refill_edge.vigil
python -B -m unittest "$m.test_guard_retry" "$m.test_guard_retry_model" "$m.test_idle_guard" "$m.test_idle_guard_native" "$m.test_lone_head"
```
