[Blood admission](../next_turn/) / [Issue #303](https://github.com/davidfowl/wirelab/issues/303)

# Can we give a returning client more time?

**Keep the shipping listener.** A disposable 400 ms reuse guard
prevented the observed failures in four deliberately paused runs.
After a fresh round of replies it also made **15 of 48** new clients
miss one second across six bursts, including an independent repeat.

## What did the client know when it wrote?

The [original experiment](../../../tests/server/admission/handover/window/watch/batch/qualification/parked/)
lost two requests on reused connections. We rebuilt its ordinary watcher
from 4aec035c. The watcher source matched exactly. The executable hash
differs, so these are new trials. The same 16 clients compete for eight
places. Each checks for EOF before sending and honors an announced close.
They sleep 30 ms between requests, occasionally 100–400 ms.

[First order](0.jsonl.gz) and [reverse order](1.jsonl.gz) each ran
a three-second crowd on CPU 0 and a fixed 128 replies per client
with the listener on CPU 1 and client on CPU 0. All **16,341 replies**
passed across twelve launches. Plain runs used the original drivers.
Client observation added a Linux TCP state sample immediately before
writing and recorded the first reader EOF or exception notification.
The watcher diagnostic also logged admissions, rescues and retirements.

| Listener and client | Verified replies | Reuse losses | Noticed EOF | Forced retirements observed |
| --- | ---: | ---: | ---: | ---: |
| Ordinary, plain | 5,436 | 0 | 0 | Unmeasured |
| Ordinary, client clocks | 5,453 | 0 | 0 | Unmeasured |
| Diagnostic, both clocks | 5,452 | 0 | 0 | 0 |

The largest observed wake delay was 71.634 ms. All 10,905 sampled
writes saw TCP_ESTABLISHED. These launches did **not** reproduce the
two historical losses. The host, scheduling, instrumentation and order
of preceding work can change the outcome.

## How can a successful write still lose a request?

In [four separate controls](control.jsonl.gz) we blocked the client
event loop for 300 ms once. We kept the original crowded verdict.
All four failed. The following times are milliseconds from starting
the pause, in the two runs with watcher events.

| Event | Pause inside first short wake | Pause between turns |
| --- | ---: | ---: |
| Previous request queued | Before pause | −0.335 |
| Final readiness check through retirement | 218.346–218.405 | 219.251–219.317 |
| Client verified previous reply | −30.363 | 300.391 |
| Reuse write began | 300.255 | None |
| Reuse write returned | 300.446 | None |
| Reader received EOF notification | 300.669 | 300.547 |
| Client outcome | Lost at 300.976 | Noticed EOF at 330.857 |

In the first column the client was due back before retirement. At
the next write the kernel already reported TCP_CLOSE_WAIT. The event
loop had yet to report EOF. In the second column the client processed
a successful reply after the server had retired the connection and
saw EOF before the next send. The two client-only controls had two
lost writes and one noticed EOF. All three lost writes across both
listeners sampled CLOSE_WAIT and returned before EOF notification.

[Replay](replay.py) checks write intervals against send and queue stamps.
It distinguishes notifications during local shutdown and joins watcher
events by source port, place and admission generation. A state sample
cannot establish a packet's arrival time. A local write cannot prove
peer receipt. The observer only sees notifications after it attaches.
These are controlled orderings, with no causal attribution to past runs.

Reviewer `reuse_review` found that changing the recorded pause to the
right duration at the wrong time still passed replay at 2bbbeac3.
The [regression tests](test_replay.py) now move it outside the workload
and swap its position. Playback requires the pause to span the affected
sleep or pending reply, with no intervening client event. A recorded
retirement must fall inside that interval for a lost or noticed peer.
In a separate archive of bcc9845e the reviewer verified all six tests,
the proof and the 14 failed rows. All 24 changes to the pause position
or label were rejected.

## What did the 400 ms change buy?

The [second comparison](trial.py) uses the later [guarded refill](../return_seat/)
at 9eb7bbdd for both arms. It gives an owner with a previous reply the
longest planned client sleep before a positive scan. The guard vetoes
the oldest choice without skipping to a younger one and excludes
protected owners from the budget. It retains longer existing waits,
fresh demand checks, confirmation and the last readiness check.
A connection with no completed request gets no extra time.

| Workload across [both](first.jsonl.gz) [orders](reverse.jsonl.gz) | Guarded refill | 400 ms minimum age |
| --- | ---: | ---: |
| Paused at wake, two runs | 3 lost requests | 0 |
| Paused between turns, two runs | 4 noticed EOFs | 0 |
| One arrival behind 24 owners, worst reply | 50.93 ms | 151.06 ms |
| Eight behind eight after settling, worst reply | 770.26 ms | 862.92 ms |
| [Eight behind eight just after reuse](recent.jsonl), late replies | 0/32 | 10/32 |
| Same fresh workload, range for client eight | 869–921 ms | 1,171–1,222 ms |

The single waiter displaced exactly one owner each time. Every fresh
burst displaced exactly eight owners and all eight new clients completed
another GET. Reviewer `turn_build` rebuilt the new native binary with
the same SHA-256 and [repeated the two fresh phases](review.jsonl) in
reverse phase order. Client eight took 1,144 and 1,232 ms. Five more
replies were late.

In the four paused trials per arm the original refill used 358 ms
of server CPU and 854 ms of client CPU for 2,379 replies. The proposal
used 334 and 775 ms for 2,400 replies. Maximum peak RSS was 2,616 and
2,624 KiB respectively. The six settled bursts per arm cost 25 and
37 ms of server CPU in aggregate. These short runs on a shared host
do not establish a speed advantage.

## Why the extra wait cannot work for every burst

The one-second deadline includes connect, send and full verification.
Under [our local rules](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
a full eight-place table can retire only one owner per scan. With
continuous demand, no voluntary departures and the paired watcher's
100 ms spacing, seven more decisions cost at least 700 ms. Waiting
300 ms after all arrivals for the first decision exhausts the deadline
even before writing a reply.

[Return.lean](Return.lean) proves the general spacing bound and a
conditional consequence for the proposed guard. If the oldest idle
stamp follows the start of refresh, the first positive scan waits at
least 400 ms from refresh. Confirmation adds 50 ms. The eighth
decision is then at least 1,150 ms from refresh. An eighth client
starting within 150 ms of refresh must miss the strict deadline.
The six captures started it within 40 ms.

[Boundary checks](boundary.py) compare the actual Blood predicate
with an independent Lean addition rule on 20 inputs. Changing less
than to less than or equal fails at equality. The arithmetic assumes
ordered clocks without overflow. The socket checks verify client
times, displacement and reuse. They do not establish the internal
idle stamps or prove the native listener implements all hypotheses.
The bounded [departure model](../../../tests/server/admission/handover/window/watch/batch/departures/)
and [claim model](../return_seat/) check ownership separately.

RFC 9112 §9.5 allows asynchronous closure. The measured conflict
concerns a particular admission schedule and a stronger local goal.
A future design needs to account for the service time of the whole
queue when it protects the first owner. Keep both deadlines and the
older ordinary failures visible.

## Reproduce

Linux x86-64 with CPUs 0 and 1, Python 3.12.14, Lean 4.19.0,
Blood 0.0.19 (5e13f0cd), Clang and LLD 19. Use a checkout with history.
Blood check and lint completed with unused-effect advice. Rebuilding
the ordinary and diagnostic programs here reproduced both new hashes.

```sh
source env.sh
m=bench.blood.reuse_clock
python -B -m unittest "$m.test_replay"
python -B -m "$m.boundary"
python -B -m "$m.replay"  # exits 1 with 14 failed rows including controls
out=$(mktemp -d)
python -B -m "$m.build" "$out/bin"
python -B -m "$m.trial" "$out/ab" build
```

Run the captures serially. Here the host denied network namespaces,
so we omitted the launcher under the shared exclusive loopback lock.
Keep all files, including failures. Run both orders even on exit 1.
The control command records verdicts in the rows. Replay checks them.
The review file came from another native build.

```sh
set -o pipefail
run_reuse() { python tools/netns.py taskset -c 0,1 python -B -m "$m.$1" "${@:2}"; }
for block in 0 1; do
  run_reuse capture "$out/bin" "$block" | gzip -n > "$out/$block.jsonl.gz"
done
run_reuse control "$out/bin" | gzip -n > "$out/control.jsonl.gz"
for order in first reverse; do
  run_reuse trial "$out/ab" "$order" | gzip -n > "$out/$order.jsonl.gz"
done
run_reuse recent "$out/ab" > "$out/recent.jsonl"
cp bench/blood/reuse_clock/review.jsonl "$out/"
python -B -m "$m.replay" "$out"
```
