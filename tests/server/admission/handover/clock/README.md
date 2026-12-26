# A 30 ms pause that lasted 369 ms

At capacity Blood can retire an idle connection to serve a waiting
client. [One client](repeat.jsonl#L14) planned to reuse its connection
after 30 ms. The worker released the slot before the client woke.
The client still tried to send. It got no reply.

This is a failure of our [crowded workload](../check.py).
[RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
allows an asynchronous close. Our [local policy](../../../../../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first)
prefers to announce the close on a reply. The stronger goal of avoiding
any silent close in this workload remains open in
[#4](https://github.com/davidfowl/wirelab/issues/4).

## Which happened first?

These times are milliseconds since the worker entered its last idle
wait. In row 14, connection 111 had already received service.

| ms | Client | Worker |
| ---: | --- | --- |
| 0 | | Begins waiting for the next GET |
| 12.355 | Finishes checking the preceding reply | |
| 12.443 | Requests 30 ms of sleep | |
| 30.642 | | Last handover timestamp observed at both checks |
| 42.443 | Intended wake time | |
| 330.130 | | First successful idle selection |
| 380.346 | | Selects the same connection again |
| 380.372 | | Final nonblocking read has returned no data |
| 380.614 | | Has released its slot |
| 381.907 | Resumes, about 339 ms late | |
| 381.908 | Attempts another GET | |
| 387.009 | Reports a lost GET | |

In [row 5](repeat.jsonl#L5), the worker finished its empty read at
274 ms. The next wake was due at 361 ms. Even on time, the client
would have missed that read. At 465 ms it noticed EOF and reconnected
without attempting another GET on the old connection.

The [worker](../../../../../src/blood/idle.blood) gives an idle peer a
second while a handover is recent. Once the last observed move is
100 ms old, the idle threshold falls back to 100 ms. Both checks used
that short threshold on all eight affected connections. The worker
released its slot before the actual wake in all eight. Seven intended
wakes preceded the final read. A poll timeout of 50 ms between checks
does not guarantee a minimum interval. A wake can interrupt the poll.

## How often did we see it?

The [original 44 trials](../../../shutdown/handover/blood/admission.csv)
had four failures, four lost reused GETs and three EOFs noticed before
sending. They lack the timestamps to reconstruct those connections.
We kept the same eight slots, 16 clients, three seconds, seed 1, 30 ms
pause and 5% chance of a 100–400 ms pause. The ordinary check now emits
the separate counts and its inputs when it fails. Its verdict is unchanged.

We instrumented the ordinary hello example at `88b1f3c6` (old) and
`4a33f9f2` (new). Neither used listener preparation. Client, server
and zero or more competing jobs shared one CPU. Each block reversed
the previous build and load order. On the [last series](repeat.jsonl)
we saw the following.

| Build | Extra jobs | Failed trials | Lost reused GET | Lost first GET | EOF before sending |
| --- | ---: | ---: | ---: | ---: | ---: |
| Old | 0 | 2/4 | 1 | 0 | 2 |
| Old | 1 | 2/4 | 2 | 0 | 2 |
| New | 0 | 0/4 | 0 | 0 | 0 |
| New | 1 | 1/4 | 0 | 0 | 1 |

An [earlier capture](single.jsonl) stopped after 12 passes when the
port-only join reported an ambiguous accept on trial 13. We lack that
trial's verdict. The [replacement](capture.py) uses both port and
connection interval and retains the verdict on a join error. All 12
[paired trials](paired.jsonl) with zero, one or four extra jobs passed.
One port was reused. In row 4 a worker retired a connection, but the
workload ended before another attempt. A passing trial alone cannot
exclude an unannounced retirement.

## Can we tell a lost request from a noticed close?

[Four controls](control.jsonl) filled the eight slots and queued a
ninth client. The oldest peer slept for 350 ms. On both builds it
noticed EOF before sending. When we paused delivery to its reader
until after the next write attempt, it counted a lost GET instead.
In every case the waiter got its complete reply before the wake.
The distinction depends on what the client can observe at that instant.

[Timing.lean](Timing.lean) proves the short threshold requires an absent
or old move at each successful check. It also gives two schedules with
the same requested delay and different outcomes. [Replay](replay.py)
checks client and worker event order and passes the actual idle, check
and move times to Lean. The proof assumes valid monotonic times without
overflow. It covers the timing predicate only. It cannot establish the
queue state, relative rank, packet arrival, OS scheduling or compiled
Blood behavior.

Reviewer `async_inspect_review` ran both unit test modules on an
isolated export of `c119008c`. Ten tests passed. The reviewer confirmed
all eight wakes followed slot release by 1.3–190 ms and found that
synthetic records could place a client reply before handler admission
or undercount replies. The eleventh test rejects those records, unknown
outcomes and EOF observed before the final empty read returned. This
review covered the archive. It did not repeat live traffic.

## Why keep the original policy?

In a [disposable build](probe.py) we kept the longer wait whenever a
handover occurred during the current idle interval. Lean proves this
only narrows eligibility and would reject all 16 recorded choices on
the eight affected peers with those timestamps held fixed. A live
schedule can change after the first different choice.

[Queue control](queue.py) lets the first client yield its slot on an
announced close. Seven others are already idle. Client nine occupies
the freed slot with a partial request. We then time client ten through
its entire checked reply. The [existing limit](../../../../library/idle_slots.py)
is strictly under one second.

| Build at 4a33f9f2 | First block | Reversed block |
| --- | ---: | ---: |
| Ordinary rule | 150.0 ms | 149.8 ms |
| Longer wait after a move | 1,054.7 ms | 1,052.7 ms |

Both [misses](queue.jsonl) rule out shipping that change on this
evidence. A candidate needs to protect reuse and keep a waiting client
moving on the same build. Neither these few runs nor the earlier passes
establish a regression rate or a difference between versions.

## Replay and reproduce

From the repository root on Linux with Python 3.12 and Lean 4.19,
the tests check every stored series, including the incomplete prefix,
and reject changes to events and thresholds. The second command after
setup evaluates the workload itself and should return 1 for five failures.

```sh
source env.sh
p=tests.server.admission.handover.clock
d=tests/server/admission/handover/clock
python -B -m unittest "$p.test_check" "$p.test_replay"
python -B -m "$p.replay" "$d/repeat.jsonl" --blocks 4
```

To collect new evidence, use Blood 0.0.19 and a fresh work directory.
The queue command returns 1 on any missed deadline. Run the network
commands separately. This host denied namespaces so we used exclusive
ephemeral loopback ports.

```sh
work=$(mktemp -d)
mkdir "$work/old" "$work/new"
git archive 88b1f3c6 src/blood examples/blood | tar -x -C "$work/old"
git archive 4a33f9f2 src/blood examples/blood | tar -x -C "$work/new"
python -B -m "$p.probe" "$work/a" "$work/old"
python -B -m "$p.probe" "$work/b" "$work/new"
python -B -m "$p.probe" "$work/c" "$work/new" --trial
a="$work/a/examples/blood/probe"
b="$work/b/examples/blood/probe"
c="$work/c/examples/blood/probe"
sha256sum "$a" "$b" "$c"
python -B tools/netns.py python -B -m "$p.capture" "$a" "$b" --blocks 2 --jobs 0 1 4 > "$work/paired.jsonl"
python -B tools/netns.py python -B -m "$p.capture" "$a" "$b" --blocks 4 > "$work/repeat.jsonl"
python -B tools/netns.py python -B -m "$p.control" "$a" "$b" > "$work/control.jsonl"
python -B tools/netns.py python -B -m "$p.queue" "$b" "$c" > "$work/queue.jsonl"
python -B -m "$p.replay" "$work/paired.jsonl" --blocks 2 --jobs 0 1 4
python -B -m "$p.replay" "$work/repeat.jsonl" --blocks 4
```

The captures include hashes of both probes. The longer-wait probe
had SHA-256 `aa358847d5af1eafc3e23f29eabccbf5531667707240e7450f67e1bf5aa72b11`.
The instrumented copies use the example's peer lookup and log to a
temporary file. Each event has a name and a monotonic nanosecond stamp.
The stored worker accept carries a slot number. The client number is
the connection ordinal. We retain individual histories for failures
and for peers that reached both checks, plus aggregate counts.

`send` precedes the write call and `queued` records its return.
Neither proves delivery. `admit` precedes the handler, worker `reply`
follows write completion, and client `reply` follows body validation.
`notice` and `select` carry each check's observed move time.
`probe` and `retire` bracket the final empty read. `leave` follows
slot release and precedes socket close. Logging, the extra clock reads
and the host workload can alter scheduling. No packet capture or
scheduler trace identifies why a particular wake was late.
