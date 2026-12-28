# Does armed handover still work with current pending replies?

Use the Blood sources at 01cef42a. Apply only the listener hunks
from e19c5f8a, then build the same [armed example and store](armed_move.md).
Keep the current startup and pending-write allowances. Preserve #396's
recheck under the table lock and debit the selected pending reply
exactly once. RFC 9112 §§9.3.2 and 9.6 and local #303 still require
ordered replies, protected incomplete requests and the verified
waiter in less than one second. This is a temporary build only.

Expect the same slot ownership and queued-waiter rules with one,
two and four watches sharing the same eight seats and workers.
Check the ordinary example, handover and both orders of the split
client including untraced runs. Check full and uneven store demand
at 512 total slots. Keep failures and the earlier builds.

## Fix the aggregate pending allowance before comparing widths

The first port is a control. A shared RequestBodyBudget leaves
max_pending_response_bytes at its per-listener default. With up to
four watch rooms this raises the sum of pending reply targets from
128 to 512 MiB. Keep those runs separate. In a second build pass
128 MiB divided by the watch count to every room, independent of
connection count. Expect a sum of 128 MiB at all three widths.
The shared body reservation stays at 128 MiB. Unused pending credit
in a quiet room cannot be borrowed by a busy room. Neither target
bounds RSS or active writes. Changing the allowance must preserve
the same handover, split and full-table checks.

## Keep the budget fix, leave admission open

At one, two and four watches the fixed host sets **128, 64 and
32 MiB per room**. The original host gave each room 128 MiB.
Both share eight workers, one listener socket and one request body
budget. The [builder](current_main.py) exports the pinned tree and
applies just the changes to idle.blood and room.blood in e19c5f8a
before the same armed transformation. All four check, lint and build
steps succeeded with lint advice. The old generators keep their pins.

Both builds passed all six public and handover gates. With 512
places and up to 65 queued arrivals, each passed all 12 full and
eight uneven cases. The longest wait in the full checks was
328.850 ms for the control and 306.389 ms with a fixed total.
The fixed store also verified [561 ordered replies](fixed-main-bodies.txt)
including interleaved request bodies. These small replies do not
drive the pending target to exhaustion.

| Host | Public | 512 slots | Uneven | Split | Independent reverse |
| --- | --- | --- | --- | --- | --- |
| Per room | [6/6](current-main-gates.txt) | [12/12](current-main-full.jsonl) | [8/8](current-main-skew.jsonl) | [5/12](current-main-split.jsonl.gz) | [7/12](current-main-split-reverse.jsonl.gz) |
| Fixed sum | [6/6](fixed-main-gates.txt) | [12/12](fixed-main-full.jsonl) | [8/8](fixed-main-skew.jsonl) | [0/12](fixed-main-split.jsonl.gz) | [3/12](fixed-main-split-reverse.jsonl.gz) |

**All 12 traced fixed checks missed the one-second limit.** In 11
the first possible sender was already late. With four watches in
the first order it attempted at 999.796 ms and verification took
until 1004.199 ms. The nine ordinary failures have no intermediate
clocks. Even at one watch with identical configured allowances,
success fell from 5/8 to 1/8. The two runs were sequential, with
different process schedules and different binaries. This does not
establish that the new allowance caused the timing change.

Median CPU and maximum RSS cover all eight split runs per row.
For the four traced runs, take separate medians of the earliest
final sender's total excess sleep, its 39 earlier exchanges and the
time from its final attempt through waiter verification. Exchanges
and the tail include scheduling and both endpoints. Times are ms,
RSS is KiB. No throughput ranking follows from these checks.

| Target | Watches | Ordinary | Traced | Server CPU | Client CPU | Peak | Excess sleep | Exchanges | Tail |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Per room | 1 | 2/4 | 3/4 | 26.816 | 56.292 | 2716 | 10.213 | 13.714 | 1.377 |
| Per room | 2 | 2/4 | 1/4 | 34.829 | 64.783 | 2852 | 17.099 | 18.970 | 1.063 |
| Per room | 4 | 1/4 | 3/4 | 42.659 | 59.702 | 3132 | 10.602 | 14.411 | 1.152 |
| Fixed sum | 1 | 1/4 | 0/4 | 35.569 | 72.110 | 2732 | 18.186 | 21.799 | 1.718 |
| Fixed sum | 2 | 2/4 | 0/4 | 42.200 | 72.686 | 2864 | 13.774 | 22.149 | 1.911 |
| Fixed sum | 4 | 0/4 | 0/4 | 57.589 | 86.408 | 3132 | 14.136 | 20.965 | 1.822 |

[Six uninstrumented reuse cases](fixed-main-reuse.jsonl) verified
8,144 replies without lost requests, early EOF or a cut batch.
Keep the [earlier failures](armed_reuse.md). On the same 2,048
checked GETs, one, two and four watches spent 515, 574 and 855 ms
of server CPU. Reused p99 was 2.74, 2.92 and 8.93 ms. This is one
order with a single server CPU. It gives no reason to default to
four watches there.

## What the checks establish

rattle_watches rebuilt both examples to the same hashes and ran
both reverse orders. blood_hot reviewed the pending and startup
paths. The [input checks](test_current_main.py) compare both emitted
rooms to the prior build with the pinned #396 accounting section,
and compare listener, application and shutdown to main byte for byte.
They check all seven calls and run the extracted arithmetic in native
Blood. Giving each room the whole target fails above one watch.
The [native debit fixture](test_current_debit.py) from admission_model
executes the generated candidate, sit, stand and oldest-reply
decisions. It caught missing and double debits, counting an upload
as idle and picking an empty reply. It uses one scripted table,
stubbed publication and no real lock contention.

The pinned [memory scenario](https://github.com/davidfowl/wirelab/blob/01cef42a/spec/vigil/make_room.vigil)
retains the empty-room counterexample with two workers and one
place. In-flight workers can temporarily exceed the target.
The [startup scenario](https://github.com/davidfowl/wirelab/blob/01cef42a/spec/vigil/blood_start.vigil)
covers the opt-in barrier. This host uses Shutdown.new() and
does not exercise the opt-in path. Both scenarios and their mutants
were run separately. The measured marks are for the existing
partial admission rule only. [Lean](coincident.md) checks the
observed path arithmetic and [TLC](ArmedMove.tla) covers the same
bounded owner and wake model. Neither proves OS scheduling progress.

## Repeat

Use the [armed setup](armed_move.md#repeat), a fresh output folder
and the same timing lock. Fetch the pinned main commit if necessary.
Run once as shown, then use variant=current-main, omit --fixed
on both builds and substitute the control store hash from
[test_current_main.py](test_current_main.py). Run bodies and reuse
only for the fixed build. Rebuild each example for the reverse
capture with --reverse and a fresh path. All four split captures
exit 1 on replay because of the retained failures.

```bash
m=bench.blood.current_refill.global_watch
variant=fixed-main
pin=7fe850629529fc03d2b0a8ea0896ea2b240999af6e3ea98b13eb0159e3bceffa
python -B -m "$m.current_main" "$out/example" --fixed
python -B -m "$m.current_main" "$out/store" --store --fixed
taskset -c 0,1 python -B -m "$m.vacancy_gate" "--$variant" --binary "$out/example"
for t in full skew; do
  taskset -c 0,1 python -B -m "$m.$t" "$out/$t.jsonl" --capture "$out/store" --sha256 "$pin"
done
for t in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$t" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.armed_reuse" "$out/reuse.jsonl" --capture "$out/example" --policy fixed
taskset -c 0,1 python -B -m "$m.vacancy_gate" "--$variant" --binary "$out/example" --split "$out/split.jsonl.gz"
```

Offline checks with Blood, Lean, TLC and Vigil on the same inputs:

```bash
m=bench.blood.current_refill.global_watch
for name in make_room blood_start; do
  git show "01cef42a:spec/vigil/$name.vigil" > "$out/$name.vigil"
  "$VIGIL" check "$out/$name.vigil"
  "$VIGIL" mutants "$out/$name.vigil"
done
python -B -m unittest "$m.test_current_main" "$m.test_current_debit" "$m.test_eight_split" "$m.test_armed_move_model" "$m.test_armed_move_native" "$m.test_armed_reuse"
```
