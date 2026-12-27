# Does a full partial head need a second block to wait?

[#291](https://github.com/davidfowl/wirelab/issues/291) · [Previous listener](../lazy/)

## Expected behavior

RFC 9112 [§2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
defines message syntax and [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires ordered replies. Keep the exact bytes, line start, one
head deadline, slot and handoff limits from §648. A partial head
filling a 4 or 8 KiB block should keep that block if no more bytes
have arrived. On progress append every received byte once. On EOF
use the original truncated-head path. Count extra receives, heap
charges and peak retained capacity separately. Keep the strict
one-second prompt check. Disposable builds only.

## Defer growth until a byte arrives

In the [previous listener](../lazy/), filling the block left no
spare room. Asking for more could double the block even on
`WouldBlock`. The [disposable edit](build.py) asks for one byte
in a separate buffer at exactly full capacities of at least 4 KiB.
Append that byte once if present. Keep the transport result, the
original deadline and the watcher's existing handoff. Smaller
buffers follow the previous path.

The client pauses one byte before capacity, at capacity, then one
or 17 bytes later. At each pause it reads the saved bytes back from
the instrumented listener before writing more. Each completed POST
echoed `xyz` and the following pipelined GET returned its own body.
[Forward](first.jsonl) and [reverse](reverse.jsonl) results agreed
byte for byte after reversing the order. Each cell shows previous
then probe.

| Full prefix | Parked capacity | Heap bytes charged on the empty read | Positive reads on +17 |
| ---: | ---: | ---: | ---: |
| 2,048 | 4,096 → 4,096 | 4,104 → 4,104 | 1 → 1 |
| 4,096 | 8,192 → 4,096 | 8,200 → 72 | 1 → 2 |
| 8,192 | 16,384 → 8,192 | 16,392 → 72 | 1 → 2 |

The 2 KiB control makes the same two replies while still growing
on a miss. A reply check alone misses that growth. All handoffs
after the initial pause transferred the buffer without an explicit
copy. Guest and slot sizes remained 368 and 376 bytes.

**Only the wait gets smaller.** Even +1 grew the block to twice
the full size. The eligible probe spent 72 bytes on the empty read
and another 72 on resumption, adding 144 bytes and two allocations
over the two visits. With +17 it took two positive reads instead
of one. Preserve the [previous single-read check](../run.py)
on its own workload. This alternative cannot claim that property
here. Peak parked capacity is still 16 KiB. Keep #291 open and
the shipping listener unchanged.

[Four more clients](eof.jsonl) half-closed at 4 or 8 KiB. Both
listeners returned an empty 400 with announced close and EOF.
This exercises the local truncated-head response allowed by
[RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8).
The [plain probe](guards.log) served a fresh reply 45 ms from
the first of 160 slow connections, including setup. It passed
130 splits. With 32 trickling clients its worst prompt time was
6 ms. The deadline check ended in 11.0 s. These public guards
do not force exact full blocks. No throughput or CPU comparison
here. The §648 misses remain.

## What is checked

* The first 11 fields per cut retain the [cursor trace](../packed/).
  Then come bytes on entry, receive attempts, scratch offers,
  scratch appends, capacity before the last attempt, total heap
  bytes and allocations around receives, and the same two counts
  on the last attempt. This includes scratch and append work.
  The counters exclude parking and parser work. They cannot
  establish RSS, allocator reuse or the cost of other threads.
* [Replay](replay.py) checks this schedule, arithmetic, recorded
  builds and replies. It can reject the real previous trace in
  place of a probe or a hidden extra receive. It relies on the
  live driver for prefix and body comparisons. The one-second
  check runs before rounding. Replay also rejects 1,000 ms.
* [Lean](Probe.lean) proves byte order assuming a successful
  one-byte append and unchanged suffix, and a capacity bound
  assuming one doubling. The initial proof left a premise unused.
  It now establishes both the threshold and zero space. The
  [native test](bridge.py) extracts the generated condition,
  replacing `rx.len()` with a parameter. All 18 cases matched Lean.
  Excluding 4 KiB differed once and allowing one spare byte differed
  three times. This tests the decision separately. It does not
  prove the transport, allocator or concurrent scheduling.

## Repeat

Use Linux x64, Blood 0.0.19 (5e13f0cd), Lean 4.19.0, Python 3.12.14
and a full checkout. The §648 source pin 9f587a2d and 9d33627c
have identical Blood files. Keep temporary builds outside Git.
The plain build passed six native tests. All three passed check
and lint with unused-effect advice. Reviewer `root` repeated
the reverse schedule from a separate cffc32f9 archive with the
same traced binaries, reproduced the helper tests at 6b479c86
and verified the four EOF responses and replay checks.

```sh
source env.sh
export TMPDIR=$(mktemp -d /tmp/full-head.XXXXXXXX)
out="$TMPDIR/results"
m=bench.blood.resume.full
python -B -m "$m.bridge"
python -B -m unittest "$m.test_full" bench.blood.resume.lazy.test_lazy
python -B -m "$m.replay"
python -B -m "$m.build" "$out"
python -B -m "$m.build" "$out" --plain
```

Reserve port 18097. Use `python tools/netns.py` before each listener
command on hosts that allow namespace creation. Ours denied it, so
we serialized exclusive loopback with the shared timing lock.
The following records fresh observations. Replay checks the bundled
files. Other segmentations or compilers may give different results.

```sh
taskset -c 0 python -B -m "$m.run" "$out" > "$out/first.jsonl"
taskset -c 3 python -B -m "$m.run" "$out" --reverse > "$out/reverse.jsonl"
taskset -c 3 python -B -m "$m.run" "$out" --plain > "$out/guards.log"
taskset -c 3 python -B -m "$m.run" "$out" --eof > "$out/eof.jsonl"
```
