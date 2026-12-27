# Did the worker actually wait?

[Issue #291](https://github.com/davidfowl/wirelab/issues/291) · [Connection policy](../../../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection) · [Buffer experiments](../size/)

Blood can wait up to 5 ms for the next request after sending a body of
at least 32 KiB. A client that sends the first 65 bytes of its next GET
immediately might find the same worker still listening. It might also
find a different worker. Getting the expected response tells us little
about the route it took.

The [store](https://github.com/davidfowl/wirelab/blob/61ffac65/comparison/boundary/blood/main.blood)
returns bytes we put under the same key on every run. The
[response writer](https://github.com/davidfowl/wirelab/blob/61ffac65/src/blood/application.blood#L784-L800)
marks a large separate body. To [wait locally](https://github.com/davidfowl/wirelab/blob/61ffac65/src/blood/idle.blood#L55-L94)
the worker needs an empty receive buffer, at least two other free workers,
space in the listener and access to the shared poll set. It takes the
socket out and a watcher [puts it back](https://github.com/davidfowl/wirelab/blob/61ffac65/src/blood/room.blood#L279-L305)
after the worker gives up the connection.

## One byte changes which path is possible

[Disposable diagnostics](diagnostic.py) count calls to the worker's
private poll, the time charged to that wait, whether it reported an
event and the length of the head saved when that visit returned.
Each entry below counts **first replies followed by a local poll and
a saved partial head** out of 160. The server ran the split schedule
once per cell on CPUs 0 and 1. We exclude these builds from timing.

| Body bytes | [Copy](trace.jsonl.gz) | Spare | Rounded | [Threshold raised one byte](shift.jsonl.gz) |
|---:|---:|---:|---:|---:|
| 5 | 0 | 0 | 0 | 0 |
| 32,767 | 0 | 0 | 0 | 0 |
| 32,768 | 92 | 107 | 89 | 0 |
| 65,536 | 70 | 74 | 72 | 84 |

Every observed poll in the three ordinary traces reported an event
and the worker saved 65 bytes. The reverse inference fails. At 32,767
bytes the Spare build saved a partial head immediately after 56 replies
without a single private poll. Zero saved bytes says nothing about a
later visit. These counts depend on scheduling.

The altered build changed only the threshold from 32,768 to 32,769
bytes in the Copy diagnostic. It returned all 2,092 expected replies.
At exactly 32,768 it still saved 50 partial heads directly after
replying. It never entered the private poll there. The [replay
test](test_after.py) rejects this trace under the original policy.
Testing only 5 bytes and 64 KiB would have missed the change. We
require a witness in each eligible group, so a run where no worker
gets the opportunity is inconclusive and fails the coverage check.

## What the timings include

The [driver](run.py) opens 160 connections and a separate probe socket.
It reads and checks one initial reply per connection in turn and sends
the next request immediately. Every 16 connections it checks a probe.
The second GET includes a padded field and the third GET follows in
the same write as the end of the second. Their reply bodies differ so
that reading them in reverse order fails.

- **Whole** sends the complete pair in one write. Probes run during
  33 pauses while the driver leaves the two small responses unread.
- **Split** sends the first 65 bytes, then 32 one-byte writes and one
  64-byte write to each peer. Each group of 160 writes is followed by
  a probe and the same requested 5 ms pause. Then the driver sends
  the final delimiters and the third GET. TCP may combine writes.

Both schedules drain both replies and check the same 523 responses
per launch. The driver logs connection setup, initial responses, time
to send each group, probe round trips and actual pauses separately.
The response timing starts immediately before sending a probe on the
existing socket and includes client scheduling and body validation.
One second or longer fails. Admission of a new socket is a separate test.

We used the uninstrumented [pinned builds](../after_large.py) from
61ffac65. Copy asks for 8 KiB. Spare uses available space first and
still copies the partial request. Rounded also transfers a suitable
buffer or copies into power-of-two storage. Repeat launches the Copy
executable again. All four run in balanced order over eight rounds
per body size and schedule. We reverse the order of the eight input
patterns on even rounds.

## What can the model see?

The [Watch model](../../../../tla/Watch.tla) remembers data arriving
while a worker is away from the shared poll set. Its normal configuration
has two workers, two connections, at most two sends per connection and
at most one permanently stuck worker. With weak fairness for Guard and
Offer and strong fairness for noticing stop, taking the watch, worker
steps and seeing or rejoining a connection, TLC checked 58,704 distinct
states. The model has no clock or reply sizes.

We [added an assertion](model.py) that every connection always stays
in the shared set. TLC found a counterexample through `Leave`. Then
we disabled `Leave` entirely. The extra assertion and **all original
checks** passed in 24,852 distinct states. A worker can serve a request
and return directly to the shared path. Eventual service can hold even
when no worker ever takes the optimization. Neither run establishes
a latency bound. The mutation tests and the trace answer different
questions from the model.

## Keep the current read policy

All **267,776 measured replies** passed in 512 uninstrumented launches.
The slowest of 22,016 probes took 26.82 ms. With a 64 KiB first reply,
Rounded reduced median memory in both placements. Its median worst
probe improved on shared CPUs and regressed on separate CPUs.

Each cell shows **server CPU µs per reply / worst probe µs / process
PSS KiB**. These are medians across eight launches. We sampled PSS
after the 33 pauses and before the final drain. Whole has already
sent both following requests at this point. Split still has an
incomplete head. Compare across each row. The [full report](report.py)
also shows both threshold sizes, the time spent sending to 160 clients
and the final PSS before closing sockets.

| 64 KiB first | Copy | Repeat | Spare | Rounded |
|---|---:|---:|---:|---:|
| [Shared](shared.jsonl.gz) whole | 51.9 / 415 / 3111 | 55.6 / 735 / 3050 | 51.8 / 497 / 3082 | 53.0 / 528 / 3022 |
| Shared split | 102.9 / 2009 / 3330 | 90.7 / 975 / 3330 | 98.0 / 789 / 3318 | 85.0 / 794 / 3262 |
| [Separate](apart.jsonl.gz) whole | 35.7 / 314 / 3302 | 44.2 / 571 / 3191 | 39.0 / 313 / 3245 | 38.5 / 273 / 3172 |
| Separate split | 81.9 / 839 / 3327 | 84.7 / 1212 / 3339 | 81.4 / 1581 / 3310 | 82.1 / 1677 / 3132 |

Rounded used less PSS than both controls in 6/8 shared and 7/8 separate
split rounds at 64 KiB. Its worst probe beat both in 4/8 and 2/8.
Across all four first sizes it beat both on that latency measure in
8/32 shared and 13/32 separate split rounds. The two Copy launches
alone differed by over a millisecond in their shared 64 KiB split
medians. We have no consistent speedup. The earlier
[allocation measurements](../size/) used a different workload.

## Time before the first probe

Opening all 161 sockets took more than one second on **35 of 256**
shared launches, up to 1,049 ms. On separate CPUs the maximum was
35 ms. We repeated just the 64 KiB split schedule in 32 fresh
launches per placement with a client clock around each socket open
and connect. These extra launches are outside the table.

- [Shared](setup.jsonl.gz) had five individual calls over one second
  out of 5,152. Three were socket 130, one 141 and one 146. They took
  1,013 to 1,030 ms. Copy, Spare and Rounded all saw one or more.
- [Separate](setup-apart.jsonl.gz) had none out of 5,152. The longest
  took 2.11 ms. All subsequent probes in these two extra runs finished
  within 64 ms.

The [configured backlog](https://github.com/davidfowl/wirelab/blob/61ffac65/src/blood/listener.blood#L24-L32)
is 128 and the connection limit is 512. We did not observe the kernel
queue, the accept call or an individual worker during these delays.
They occurred before these peers sent any request. A successful probe
on an open socket cannot settle [admission progress](https://github.com/davidfowl/wirelab/issues/303)
or exclude a delay between probes.

## Repeat

Run from the repository root on Linux x86-64 with history for 61ffac65,
Blood 0.0.19 and the pinned TLC jar. We ran the clients serially
in private loopback namespaces, on CPUs 0 and 1 together or with
the client on 0 and server on 1. A build and a TLC run on CPU 4
overlapped parts of the measurements. CPU placement does not isolate
all shared resources. Reviewer `dispatch_review` checked the three
ordinary traces, the changed threshold, shared runs and model
assumptions independently.

```bash
source env.sh
p=tests.server.partial_heads
m=$p.after_reply
python -B -m unittest "$m.test_after"
python -B -m "$m.report"
python -B -m "$m.model"  # set TLC_JAR to the jar used by tla/check-watch.py

out=$(mktemp -d)
python -B -m "$p.after_large" "$out/plain" --build
python -B -m "$m.diagnostic" "$out/checked"
python -B -m "$m.diagnostic" "$out/checked" --shift
run_client() { python tools/netns.py taskset -c "$1" python -B -m "$m.run" "${@:2}"; }
run_client 0,1 "$out/plain" > "$out/shared.jsonl"
run_client 0 "$out/plain" --apart > "$out/apart.jsonl"
run_client 0,1 "$out/checked" --trace > "$out/trace.jsonl"
run_client 0,1 "$out/checked" --shift > "$out/shift.jsonl"
run_client 0,1 "$out/plain" --setup > "$out/setup.jsonl"
run_client 0 "$out/plain" --setup --apart > "$out/setup-apart.jsonl"
python -B -m "$m.report" "$out"
```
