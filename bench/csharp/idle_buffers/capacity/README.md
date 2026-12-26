# Can a smaller response writer keep a single write?

**Yes for the tested messages.** The original 256-byte experiment split
the head and a 1 KiB body. A different rule preserved a single write on
that message and up to the original exact fit. This is an experiment for
[#296](https://github.com/davidfowl/wirelab/issues/296). The library
still starts at 8 KiB.

## Which limit controls the write?

The [writer](../../../../src/csharp/ResponseBuffer.cs) can grow when it
appends a body. The [caller](../../../../src/csharp/Application.cs)
decides whether to append before that growth happens. In the smaller
writer an 80-byte head leaves 176 bytes in the first array. Checking that
space alone sends the 1 KiB body separately.

In [the candidate](build.py) we start with a 256-byte rent. For the
placement decision we pass the larger of actual free space and the space
an 8 KiB buffer would have left. Append still checks the real capacity
and copies the head if it has to grow. Suppression, chunking, generated
responses and the clear-on-return policy use the existing code.

| Capacity | Head | Body | Available before growth | Action |
|---:|---:|---:|---:|---|
| 256 | 80 | 3 | 176 | Append in place |
| 256 | 80 | 1,024 | 176 | Grow and append |
| 256 | 80 | 8,112 | 176 | Exact fit after growth |
| 256 | 80 | 8,113 | 176 | Write original body separately |

[Lean](Capacity.lean) proves that for a valid count and an array of at
most 8 KiB, the decision for nonempty, fixed-length content agrees with
the 8 KiB limit. It bounds the combined content. The doubling request is
also bounded by 8 KiB if the old capacity is at most 4 KiB. The pool can
return a larger array. The [existing compiled selector proof](../../../../lean/BodyWrite.lean)
takes the available space as an input. Neither proof verifies the new
caller's computation, allocation, copies, or completion of actual I/O.

[The stream test](Boundary.cs.in) uses a real 97-byte closing head.
It checks 3, 1,024, 8,095, 8,096 and 65,536 bytes, fresh and after a
persistent reply, with both a buffered slice and a generated body.
It checks write counts, the original slice for separate writes, status,
Date, length, body, close and no dispatch of the next queued request.
These are synchronous completions at the Stream API. Network packets
can differ. Delayed buffer ownership needs separate coverage.

At [e21f1c01](https://github.com/davidfowl/wirelab/commit/e21f1c01)
the independent reviewer `admission_gap_reviewer` rebuilt all three
variants and reproduced the Lean result, 20 passing cases each on stock
and grow, and two writes instead of one at 1,024 bytes on compact.

## Did it cost more CPU?

**Inconclusive. Keep the current implementation.** The growing writer
used less proportional memory than both controls in all 12 comparisons.
The CPU and latency results varied even when launching the same binary.
For the three-byte reply the growing writer used more CPU than both
controls twice, and its median p99 exceeded both controls.

[The rerun](trials.csv) checked 1,188,000 replies, including 720,000
timed requests and 36,000 checks after sampling. All 36 launches drained.
Each table cell is a median across six launches.

| Body | Writer | CPU µs/GET | GET/s | p99 ms | Allocated B/GET | PSS MiB |
|---|---|---:|---:|---:|---:|---:|
| 3 B | Stock | 103.82 | 12,221 | 2.51 | 280.11 | 65.14 |
| 3 B | Same binary | 122.15 | 10,320 | 2.62 | 280.09 | 65.11 |
| 3 B | Grow | 113.71 | 10,731 | 2.92 | 280.11 | 56.21 |
| 1 KiB | Stock | 136.03 | 9,607 | 3.51 | 280.05 | 66.24 |
| 1 KiB | Same binary | 95.87 | 13,718 | 2.19 | 280.04 | 66.09 |
| 1 KiB | Grow | 94.84 | 13,162 | 2.41 | 280.08 | 58.46 |

Within each round, compare grow with the midpoint of the controls.
Median PSS fell 17.5% for 3 B and 13.1% for 1 KiB. The former's CPU
change ranged from −43.1% to +160.0%. For 1 KiB the median CPU change
reversed from +8.5% in the first series to −13.7% in the rerun.
Neither series establishes CPU parity. All three builds allocate about
280 B per warm GET. The arrays have already grown by then. A future
comparison should isolate first-use growth, repeated reuse and long
fields on dedicated hardware before changing the library.

## What did the timing include?

The [Go scale client](../../../scale/main.go) checks the status,
body length and every byte. The [listener](Program.cs.in) has 1,024
slots and returns a fixed buffered body. Each launch keeps 1,000 peers,
cycles through them with four requests in flight, warms up with 12,000
GETs and measures 20,000 more. Every ordering of the candidate and two
launches of one stock binary runs once per body size. The independent
units are six rounds per size. No collections are forced.

CPU uses the server process clock from release of the warm client until
receipt of its summary, including time the server spends while the
client sorts samples. GET/s uses the client's measured loop. The p99
clock starts after taking a socket from the queue. It excludes the time
a socket waited its turn. Allocations come from server counters around
the interval, including diagnostics. PSS divides shared pages between
mappings. Sampled PSS and RSS exclude client memory and are not peaks.

The [initial trials](initial.csv) kept the client process alive while
sampling. The reviewer pointed out that Go could lose its last reference
to the sockets early. The new driver rejects warmup reconnects, requires
zero measured reconnects and checks a further reply on every original
socket after sampling. The server must count all 33,000 outcomes as
complete and drain. Skipping one of 12 final replies in a reduced control
triggered the incomplete exchange check. Identical bodies cannot detect
misattribution. This is a prompt workload with no slow readers.

## Reproduce

The recorded runs used Linux on a shared AMD EPYC 9V74 host, .NET SDK
11.0.101 with runtime 11.0.1 and server GC, Go 1.27.5, Lean 4.19.0
and Python 3.12. The client used CPUs 0–1 and server 2–3. The runner
chooses the first four allowed CPUs. Allow at least 1,024 descriptors
plus runtime overhead per process. The listener binds ephemeral
loopback ports. Run from the repository root.

```sh
mod=bench.csharp.idle_buffers.capacity
dir=bench/csharp/idle_buffers/capacity
work=$(mktemp -d)
lean -DwarningAsError=true "$dir/Capacity.lean"
python -m "$mod.build" "$work"
python -m "$mod.check" "$work"
python -m "$mod.run" "$work" > "$work/trials.csv"
python -m "$mod.report" "$work/trials.csv"
python -m "$mod.report" "$dir/initial.csv" --original
python -m unittest "$mod.test_report"
```
