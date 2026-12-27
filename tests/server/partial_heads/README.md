# Who keeps the bytes of an unfinished request head?

[Issue #291](https://github.com/davidfowl/wirelab/issues/291) · [Connection policy](../../../spec/CONNECTIONS.md) · [Native guards](../../library/slow_heads.py)

**Keep the existing listener for now.** In a diagnostic build we reduced
the bytes copied at worker handoff from 145,832 to 69. Under load, the
alternative sometimes left other clients waiting longer. None of the
timing trials missed the one-second target.

[Can we skip the backward line search?](cursor/) Three alternatives cut
CPU for fragmented requests. Prompt GETs sometimes lost throughput.
The comparison includes exact work counts and two native controls.

## Follow the first byte

Blood's [receive](https://github.com/anomalyco/blood/blob/e7dca729/std/os/net.blood#L970-L980)
reserves space before asking the socket for bytes. Suppose a client sends
just the letter P of POST. The listener receives it into an 8 KiB buffer,
then looks again for data. The next receive needs another 8 KiB of spare
space, even if it returns immediately with no data. Should a worker leave
that entire buffer with the connection?

| [Build](build.py) | After one byte | When the worker runs out of input |
|---|---:|---|
| Copy, current | 64 B | Copy the prefix into an empty buffer and release the old one. |
| Move | 16 KiB | Transfer the whole receive buffer and leave an empty one behind. |
| Bounded | 64 B | Transfer if capacity is at most the larger of 64 bytes and twice the prefix length. Otherwise compact by copying. |

Bounded also changes the next receive. Use any remaining space first,
then ask for at most one doubling, always capped at 8 KiB. An empty head
keeps the usual read size. The 64-byte floor follows Blood's
[bulk allocation rule](https://github.com/anomalyco/blood/blob/e7dca729/std/bytes.blood#L154-L194).
These changes act together. This comparison cannot assign their individual
shares of the savings.

[nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L1593-L1612)
reads into the space left in a header buffer and can
[copy a partial line](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L1721-L1748)
when it needs another. Its [header buffer tests](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_header_buffers.t#L112-L137)
include a pipeline and a long field value. We read those sources and
tested spare space, long fields and pipeline boundaries in Blood.
We did not run nginx here. Blood still stores the entire partial head.

## What did we verify?

[Lean](Handoff.lean) proves that any mix of successful moves and copies
preserves the prefix for every finite segmentation. Given the head
boundary, the following pipelined input is unchanged. Given the same
worker-delay credits, the deadline is unchanged. The bounded receive
asks for a positive amount within the block limit. The capacity bound
applies at handoff. The proofs assume exclusive ownership, adequate
storage, correct supplied lengths and no machine overflow. They do not
derive the parser's decision, the scheduler's credits or runtime cost.

The [diagnostic](trace.py) takes measurements on entry to a worker
visit and after the worker returns the head. The [driver](observe.py)
checks the saved bytes before sending the next part. It then checks the
echoed body and the next GET. A second pipeline starts the partial POST
in the same write as the previous GET. We checked 256 single bytes,
66 parts reaching 4,194 bytes, six parts reaching 12,366 bytes across
two long fields and three parts in that second pipeline.

| Over 331 suspensions per build | Logical bytes copied at handoff | Heap bytes allocated during visits | Allocation calls |
|---|---:|---:|---:|
| Copy | 145,832 | 4,649,634 | 709 |
| Move | 0 | 148,614 | 51 |
| Bounded | 69 | 116,918 | 69 |

A prefix that grows by one byte per suspension costs 1 + 2 + … + 256
or 32,896 bytes of handoff copies in the original. Bounded copied one
byte in this case. The logical count excludes buffer growth, parsing
and copying the completed head. The runtime's
[deep copy counter](https://github.com/anomalyco/blood/blob/e7dca729/std/rt/buf.blood#L3315-L3331)
read zero in all 993 visits, even on the copying path. Counting the
specific branch matters. Heap counters cover the whole visit on that
thread, including any previous GET. They measure allocation volume.
They cannot tell us how much remains live.

The [archive](observe.jsonl.gz) holds numeric observations only. Its
event columns are old length, new length, source capacity, parked
capacity, copied length, heap bytes, allocation calls, runtime copy
count and the two deadline readings in ns. The first deadline is read
after any worker credit. The earlier GET can start a new deadline for
the partial POST. [Replay](test_handoff.py) checks the other visits
for unchanged deadlines and tests all 331 bounded capacity decisions
against Lean. It rejects substituting the actual unconditional move
for the first bounded handoff. It cannot reconstruct individual bytes
or allocations from these numbers. Reviewer `dispatch_review` checked
the Lean file separately and reproduced the trace counts and decisions
without rerunning the timings.

## What happened to other clients?

We rotated four launches eight times per placement. Copy and Repeat use
the same binary. All timing runs used the public example without tracing.
In each launch 160 connections received the same 66 writes. A separate
client checked a GET after each group of writes, followed by a requested
5 ms pause. Each POST ended with its own four-byte body and a pipelined
GET. All 4,224 probes and 20,480 final replies passed. The slowest probe
took 66 ms. TCP can combine writes here. Only the diagnostic waits for
a confirmed handoff each time.

| Fragmented, medians | Copy | Repeat | Move | Bounded |
|---|---:|---:|---:|---:|
| [Shared CPUs](fragments.jsonl.gz), CPU µs/reply | 194 | 238 | 237 | 210 |
| Worst probe per launch, ms | 2.13 | 3.58 | 3.49 | 4.86 |
| PSS after first byte, KiB | 2,074 | 2,075 | 3,410 | 2,061 |
| [Separate CPUs](fragments-apart.jsonl.gz), CPU µs/reply | 191 | 171 | 200 | 191 |
| Worst probe per launch, ms | 2.54 | 2.57 | 6.55 | 5.06 |
| PSS after first byte, KiB | 2,072 | 2,078 | 3,904 | 2,066 |

Move exceeded both controls on first-byte PSS in all 16 rounds.
Bounded's worst probe exceeded both controls in five shared rounds and
six separate rounds. Its CPU beat both in just two rounds per placement.
We record client fan-out, probe time and actual pause separately.
The CPU window includes the 386 measured responses from the first
fragment through the last checked reply. PSS samples count process
pages proportionally. Unused capacity need not be resident.

Four prompt senders used the [scale client](client.py) with the
example's exact body, 20,000 warmups and 40,000 timed GETs per launch.
All 2,560,000 timed replies passed. Each cell shows median server
CPU µs per GET, client p99 µs and GET/s.

| Prompt | Copy | Repeat | Move | Bounded |
|---|---:|---:|---:|---:|
| [Shared](prompt.jsonl.gz) | 9.21 / 205 / 78,691 | 9.72 / 198 / 75,157 | 9.39 / 235 / 74,056 | 9.06 / 217 / 75,211 |
| [Separate](prompt-apart.jsonl.gz) | 9.02 / 191 / 87,606 | 8.77 / 184 / 91,638 | 8.73 / 182 / 92,272 | 8.64 / 191 / 91,121 |

The three plain builds also passed the original 160-peer progress,
130 splits, trickle, refusal and deadline guards. The improvement
in allocation does not establish a speedup. The [follow-up](size) separates
receive size from ownership and tests the cost of rounding.

## Repeat

From the repository root with the history for
[a1b4e4ad](https://github.com/davidfowl/wirelab/tree/a1b4e4ad).
Linux x86-64, Blood 0.0.19, Lean 4.19 and Go 1.27.5. We used private
loopback with the caller's UID mapped. Run timing jobs serially.

```bash
source env.sh
m=tests.server.partial_heads
python -B -m unittest "$m.test_handoff"
python -B -m "$m.report"

out=$(mktemp -d)
python -B -m "$m.client" "$out/load"
python -B -m "$m.build" "$out/plain"
python -B -m "$m.build" "$out/checked" --trace
for p in copy move bounded; do
    BLOOD_EXAMPLE="$out/plain/$p" python tools/netns.py taskset -c 0,1 \
        python -B -m tests.library.slow_heads blood
done
python tools/netns.py taskset -c 0,1 python -B -m "$m.observe" "$out" > "$out/observe.jsonl"
for c in fragments prompt; do
    python tools/netns.py taskset -c 0,1 python -B -m "$m.run" "$out" "$c" > "$out/$c.jsonl"
done
for c in fragments prompt; do
    python tools/netns.py taskset -c 0 python -B -m "$m.run" "$out" "$c" --apart > "$out/$c-apart.jsonl"
done
python -B -m "$m.report" "$out"
```
