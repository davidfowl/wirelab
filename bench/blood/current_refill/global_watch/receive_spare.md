# Can each worker read without growing the parked head on every visit?

RFC 9112 §§9.3 and 9.3.2 require complete messages and ordered
responses on persistent connections. Local #303 policy keeps the
current deadline and the exact unconsumed bytes with the connection,
including across worker changes. Protect every started head. Keep
the strict one-second admission check and all client pauses.

Start from [the armed example](armed_idle.md). Unlike the earlier
[prefix experiment](prefix.md), leave the small allocation with
its guest while working. Use a distinct receive buffer per leaf
worker across visits, including visits starting with no input.
For a guest without a pending upload and with head capacity at most
512 bytes, append the saved bytes to the empty worker buffer and
clear the guest's length. Let the existing park copy refill that
same guest buffer. Release empty guest storage on return. Preserve
the usual move for larger heads and resumed uploads. After success
or failure discard worker storage above two 8 KiB blocks. Otherwise
clear it before any further visit.

Expect fewer capacity increases during a series of short split
requests. Verify actual buffer sizes, all cutoff decisions and byte
identity across guests, including a delayed upload and an earlier
request followed by a new prefix. Check full and uneven admission,
ordered replies and the original ordinary and split checks at one,
two and four watches. Keep eight workers and all previous misses.
Fewer capacity increases cannot certify the admission deadline.

## Decision

Keep this as an experiment. The receive buffer grew on **one of
40 visits** instead of 40. Only **9 of 24** waiters met the split
deadline, compared with [14 of 24](armed_idle.md) on the previous
build. These runs were separate and timing varied between orders.
They establish a failure in both orders, not the size or direction
of a speed change. No throughput or Hyper comparison was run.

The [native fixture](test_receive_spare.py) starts with a saved G,
reads the rest of a GET followed by another G over loopback, checks
every byte, then simulates consuming the first request. It compares
capacity immediately before and after the actual `arrived` reads.
It also reads a full 8192 bytes after a saved G. This counts visits
with growth, excluding any growth while loading a prefix. It does
not count allocator calls or establish a reduction in RSS.

The [generator](receive_spare.py) restores input before taking a
waiting response or recording the initial length. Both helper paths
clean the buffer after the application call, including its error
return, before returning the guest. Reviewer blood_hot called out
empty guest allocations and the need to check a full read. An empty
guest now releases its storage, even on a quiet wait. The stand-alone
path owns local storage. The change is specific to Blood's visit
and guest representation.

## Where the second went

Both runs used eight slots, eight workers and CPUs 0 and 1. Each row
covers two original and two instrumented launches. CPU columns show
median process time per launch and RSS is median server high water.
Reviewer rattle_watches independently rebuilt the example from
f7b9db7b with this change, matched its digest and ran the reverse
order. Both [forward](rx-split.jsonl.gz) and
[reverse](rx-split-reverse.jsonl.gz) replays exit 1.

| Order | Watches | Under 1 s / 4 | Max wait ms | Server CPU ms | Client CPU ms | RSS KiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 1 | 1024.999 | 43.898 | 90.022 | 2694 |
| Forward | 2 | 1 | 1304.846 | 31.082 | 74.860 | 2826 |
| Forward | 4 | 2 | 1072.247 | 47.692 | 88.953 | 3132 |
| Reverse | 4 | 1 | 1134.427 | 87.613 | 175.300 | 3144 |
| Reverse | 2 | 1 | 1301.895 | 130.940 | 253.326 | 2850 |
| Reverse | 1 | 3 | 1136.703 | 45.810 | 96.471 | 2720 |

Seven misses lack traces. For seven more, every client attempted
its final suffix too late. With the remaining 30 ms pauses alone,
the [cutoff](cutoff.md) had already been reached in rounds 9, 14,
20, 23, 34, 35 and 36. Two of these runs exceeded the budget even
counting only each client's actual sleeps less its head start.
In the 1301.895 ms trace, the client attempting the first final
suffix spent 108.423 ms beyond its requested sleeps and 184.540 ms
from send completion through response verification over the preceding
39 exchanges. The waiter finished 5.698 ms after that attempt.
Neither interval isolates server execution.

The eighth traced miss is different. At two watches forward, one
client attempted its final suffix at 998.865 ms. The client that
gave up its seat attempted at 998.933 ms and verified its closing
response at 999.506 ms. Its EOF and reconnect sequence finished by
1000.176 ms. The waiter verified at 1000.271 ms. These client clocks
do not locate the server's receipt, the precise EOF or the instant
the seat became available. Keep the strict miss.

## What passed

* All six [public and handover checks](rx-gates.txt) passed.
  The [upload fixture](rx-upload.jsonl) checked 160 unfinished
  bodies, 14 large uploads and 48 fixed or chunked splits per
  watch count. At four watches it recorded 1016 ms from the first
  upload through the fresh reply. That clock includes connection
  setup. [Earlier connect traces](parent_watch.md) cannot explain
  this particular run.
* All 12 [full](rx-full.jsonl) and eight [uneven](rx-skew.jsonl)
  cases kept 512 usable seats. The partly written oldest request
  survived and the next idle owner left. With 65 waiters, the last
  client started 10.588, 2.233 and 3.249 ms into the burst at one,
  two and four watches. The longest connect-start through checked
  response took 322.528, 288.978 and 273.896 ms respectively.
  The client sends the whole burst before verifying replies.
* [Ordered reads](heads.py) checked 84 response pairs and three
  half-closes. [Interleaved visits](interleave.py) checked 384
  replies with different bodies.

## Ownership checks and limits

[Lean](ReceiveSpare.lean) proves the copy and move cases assuming
an empty worker, preservation of the requested header and current
unread tail across migration, and a bound of 128 KiB for eight
workers' idle receive capacity. Active visits, parked input, reply
storage and allocator overhead are outside that bound. The native
fixture runs 18 Lean vectors, the actual `keep_request` backup,
and two guests switching workers. It catches six changes including
copying an upload, selecting by length, skipping clears and dropping
storage at the exact limit.

[TLC](ReceiveSpare.tla) explored 144 states with two workers and
two guests, abstract byte sequences and capacities at each boundary.
[Tests](test_receive_spare_model.py) check eleven faulty variants
and four witnesses including resumption during another visit and
after its error. [Vigil](../../../../spec/vigil/refill_news.vigil)
model checked the two receive scenarios and caught three mutations.
The models assume exclusive ownership during a visit and atomic
transfers. There is no Vigil judge trace, allocator model, runtime
refinement proof or scheduling guarantee.

## Repeat

Use the [native setup](natural_vacancy.md#repeat), Blood v0.0.19,
a fresh output directory and the exclusive timing lock. The example
pin is in [vacancy_gate.py](vacancy_gate.py). To replay the split
captures omit `--binary` and its argument, keep the order flag and
use the respective recorded file. Replay full and uneven results
by omitting `--capture` and its argument. Use separate invocations
for the last two commands since both captured orders failed.

```bash
m=bench.blood.current_refill.global_watch
pin=30b24741ce87b77da9b37a701c368d840d9fb4c0b8c8da80e8fdcd343846b538
python -B -m "$m.receive_spare" "$out/example" --example
python -B -m "$m.receive_spare" "$out/store"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
python -B -m unittest "$m.test_receive_spare" "$m.test_receive_spare_model" "$m.test_reply_spare" "$m.test_head_spare" "$m.test_armed_idle" "$m.test_prefix"
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.vacancy_gate" --receive-spare --binary "$out/example"
taskset -c 0,1 python -B -m "$m.head_upload" "$out/example" --receive-spare
taskset -c 0,1 python -B -m "$m.vacancy_gate" --receive-spare --binary "$out/example" --split "$out/split.jsonl.gz"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --receive-spare --binary "$out/example" --split "$out/split-reverse.jsonl.gz" --reverse
```
