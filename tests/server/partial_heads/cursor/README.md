# When can Blood skip a search?

[Issue #291](https://github.com/davidfowl/wirelab/issues/291) · [Worker handoff](../) · [Connection rules](../../../../spec/CONNECTIONS.md)

A client sends a request in pieces. The worker has the first 38 bytes
and the next read adds one letter.

```text
GET / HTTP/1.1\r\nHost: example.org\r\nX: |a
                                       ^  ^
                               line start  next read
```

The [original listener](https://github.com/davidfowl/wirelab/blob/ca6b5db4/src/blood/idle.blood#L116-L131)
looks back over the space, colon, X and LF to locate the start of the
line. Each extra letter makes the next search one byte longer. For
1,024 letters that costs 4 + 5 + … + 1,027 = **527,872 comparisons**.

**The entire prefix fits in one line.** The unfinished line must fit too.
The [short-prefix version](https://github.com/davidfowl/wirelab/blob/5dbb1eda/src/blood/idle.blood#L116-L135)
skips the search in that case. It still checks every new byte. For example,
when a CR ends the previous read, the LF has to reach the parser.
Above the local 8,192-byte limit it uses the original search. The same
helper checks unfinished trailers. The measurements below cover heads.

## Why try saving the offset?

[nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_parse.c#L871-L903)
resumes from the buffer position and parser state it
[saves before waiting](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_parse.c#L1108-L1113).
Its [header buffer tests](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_header_buffers.t#L112-L137)
informed our pipeline and long-field cases. This was source review only.
RFC 9112 [§2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
defines message layout and [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires ordered replies on a pipeline. Neither specifies worker state.

We tried saving just the position after the last LF. When the current
line grows, that position stays fixed. Otherwise the worker searches
only the new bytes. A new head starts at zero. The
[64-bit](https://github.com/davidfowl/wirelab/blob/c8841819/src/blood/idle.blood#L22-L50)
and [32-bit](https://github.com/davidfowl/wirelab/blob/2d4296ba/src/blood/room.blood#L33-L76)
versions both grew a connection slot from 376 to 384 bytes on this build.
That is 4 KiB across 512 slots, including slots for ordinary clients.

| Backward LF comparisons | Confirmed stops | Original | Either saved offset | Short prefix |
|---|---:|---:|---:|---:|
| 38 bytes then one letter at a time | 1,025 | 527,872 | 4 | 0 |
| Several lines one byte at a time | 50 | 374 | 3 | 0 |
| 8,192-byte field after Host | 6 | 20,489 | 6 | 20,488 |
| Two heads with the second G in the first final write | 6 | 25 | 20 | 0 |

Only the saved offset helps materially on the long field. These counts
exclude checking the terminator, classifying each byte, parsing at
line endings and copying the entire prefix on each suspension. A bound
on one loop says little about the total cost of the listener.

## What did we check?

* [Lean](Cursor.lean) proves that the short-prefix decision equals a
  forward search and the original reverse search for any prefix, new
  byte count and limit. It never adds comparisons. For the cursor,
  `everyPrefix` proves the same length decision after arbitrary finite
  cuts, including empty ones, with at most one backward comparison per
  byte across the cuts. Skipping an update requires an extension that
  cannot contain LF. Storing the result in 32 bits also assumes completed
  lines have passed the 65,536-byte section budget.
* [Native checks](https://github.com/davidfowl/wirelab/blob/5dbb1eda/src/blood/idle_tests.blood)
  exercise the exact length, the byte beyond and split CRLF. Changing
  the guard to run one byte late broke the length check. Returning
  success immediately for a short prefix broke the split check.
  [Run both changes](control.py) in disposable source copies.
* [Instrumented builds](build.py) count the backward loop on one
  receive per suspension. The [driver](observe.py) checks every saved
  byte before sending more and verifies nine replies per build across
  the four cases. A single write does not tell us when the next G
  reached the receive buffer.
* A native control discarded the saved offset when the worker resumed.
  All replies and prefixes matched. [Replay](replay.py) caught the
  incorrect offset in **all four cases**. [Tests](test_cursor.py) also
  change the recorded comparison count and pipeline reset. They check
  distinct short cursor updates against Lean. Python checks long cuts.
  The 32-bit events match the 64-bit records field for field.
  The proof assumes correct transfer, reset and arithmetic. It does
  not verify the executable or the scheduler.

The numeric events record old length, starting offset used (zero when
omitted), new length, stored offset, backward comparisons, receive
changes, whether a full parse was skipped, guest bytes and slot bytes.
Replay can check counts and offsets. The live driver checks wire bytes.

## What did the server gain?

**Keep the original listener.** All three changes cut measured CPU
per reply for fragmented heads in both batches and placements.
Ordinary GET throughput fell on separate CPUs in both short-prefix
batches. A complete head normally takes the earlier `whole_head` exit.
A [separate count](short/counts.jsonl) on the original and short-prefix
builds confirmed **zero visits to the changed branch in 240,000 GETs**
including warmup. Splitting a GET after the G and waiting for the first
worker return produced one partial and one whole decision every time.

We had to wait for the second event too. The initial split control failed
when we stopped the server immediately after reading the response.
The [counter](prompt.py) now waits for the worker to log its return.
These instrumented runs change the binary and scheduling. They cannot
explain the throughput difference. Repeat the plain runs on a quiet
host before considering a change.

Each cell below shows the first batch and its repeat. In each of eight
rounds we compared the mean of two launches of a candidate with the
mean of two launches of the original. These are medians of the eight
percentage changes. Negative is better for CPU and latency, worse for
throughput. Compare within rows. Other build jobs overlapped these
trials on a shared machine with five virtual CPUs and a four-CPU quota.

| Design and placement | Fragment CPU | GET CPU | GET/s | GET p99 |
|---|---:|---:|---:|---:|
| 64-bit, shared | −8.2 / −4.9 | −5.0 / +7.6 | +7.2 / −6.9 | −12.5 / −4.4 |
| 64-bit, apart | −12.4 / −11.6 | −1.7 / +5.7 | +1.5 / −9.3 | −7.2 / +14.9 |
| 32-bit, shared | −19.2 / −10.1 | +3.0 / −1.5 | −4.2 / −1.4 | +11.4 / −10.2 |
| 32-bit, apart | −10.8 / −12.9 | −2.0 / −0.7 | +0.1 / −3.3 | +6.1 / +5.2 |
| Short prefix, shared | −19.1 / −5.4 | −3.9 / +2.3 | +5.6 / −4.6 | −11.7 / −2.1 |
| Short prefix, apart | −28.7 / −7.7 | +4.1 / +1.9 | −10.1 / −6.5 | +29.1 / +6.4 |

For example, in the first short-prefix batch on separate CPUs,
the two original launches had median fragment CPU of 252.2 and
255.4 µs per reply. The candidate measured 200.8 and 201.2.
After one byte per connection the corresponding process PSS medians
were 2,061 and 2,063 KiB versus 2,063 and 2,063.5 KiB. PSS includes
shared pages in proportion to their use. It cannot measure allocation
traffic. The [report](timing.py) includes PSS after short and long
fields, after replies and after the ordinary GET run.

All 768 uninstrumented launches used the [same workloads](../run.py).
Four senders warmed up with 20,000 GETs and measured 40,000.
The other workload sent 66 pieces to each of 160 peers. A separate
connection checked a GET after each group, then the driver requested
a 5 ms pause. Each peer finished with a four-byte echo and a GET.
Each fragmented launch charged server process CPU over all 386 replies.
TCP can combine writes. The timing run does not assume a handoff per write.

All **15,360,000 measured GETs, 25,344 probes and 122,880 final replies**
passed. The worst probe took 92.51 ms on the original and 88.82 ms
among the candidates, below one second. The driver also spent up to
370.79 ms sending a group and overslept by up to 64.10 ms. These
maxima occurred in different steps. The probe includes client and
network time. It cannot isolate the server's wait.

The separate Blood portable server run passed 374 schedules with
the short-prefix build. Under concurrent build and test load the
[large reply crowd](../../../library/slow_replies.py) finished **19
of 100** six-MiB replies, below its minimum of 20. Separate runs on
CPUs 0 and 1 finished 24 and 23. The first run used CPUs 2 and 3.
We cannot
attribute this miss to a particular change or claim a clean pressure run.

The retained boundary tests also passed on the original code. Its rebuilt
example with the new tests matched the original executable byte for byte.
Reviewers `dispatch_review` and `allocation_review` independently checked
the cursor evidence and the first pair of timing batches respectively.
They did not repeat the live timings.

## Reproduce

Linux x86-64, Blood 0.0.19, Go 1.27.5 and Lean 4.19. Use the repository
root. Replay requires no sockets. The wide capture lives here, with
[compact](compact/) and [short](short/) alongside. Each directory holds
a trace, two timing files and a repeat of both timings. The `cursor`
and `cursorRepeat` names mean the candidate in that directory, even for
the stateless version. `copy` and `repeat` always use the original binary.

```sh
source env.sh
m=tests.server.partial_heads.cursor
d=tests/server/partial_heads/cursor
lean -DwarningAsError=true "$d/Cursor.lean"
python -B -m unittest "$m.test_cursor"
python -B -m "$m.control"
for design in wide compact short; do
    path="$d/$design"
    if [ "$design" = wide ]; then path="$d"; fi
    python -B -m "$m.replay" --design "$design"
    python -B -m "$m.timing" --design "$design" --report
    python -B -m "$m.timing" --design "$design" "$path/repeat" --report
done
```

For a fresh capture, fetch the pinned commits first. Reuse the same
load generator and original binary across designs. CPUs 0 and 1 share
the first placement. The other pins the client to 0 and the server to 1.

```sh
out=$(mktemp -d)
python -B -m tests.server.partial_heads.client "$out/load"
python -B -m "$m.prompt" "$out" --build
python tools/netns.py python -B -m "$m.prompt" "$out" > "$out/counts.jsonl"
for design in wide compact short; do
    run="$out/$design"
    mkdir -p "$run/repeat"
    cp "$out/load" "$run/load"
    python -B -m "$m.build" "$run" --design "$design"
    python -B -m "$m.build" "$run" --design "$design" --trace
    cmp "$out/wide/plain/copy" "$run/plain/copy"
    python tools/netns.py taskset -c 0,1 python -B -m "$m.observe" "$run" --design "$design" > "$run/events.jsonl"
    python -B -m "$m.replay" "$run" --design "$design"
    for batch in "$run" "$run/repeat"; do
        python tools/netns.py taskset -c 0,1 python -B -m "$m.timing" "$run" --design "$design" > "$batch/shared.jsonl"
        python tools/netns.py taskset -c 0 python -B -m "$m.timing" "$run" --design "$design" --apart > "$batch/apart.jsonl"
        python -B -m "$m.timing" "$batch" --design "$design" --report
    done
done
```
