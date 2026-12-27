# Why did we copy a second time?

[Worker handoff](../README.md) · [Issue #291](https://github.com/davidfowl/wirelab/issues/291) · [Lean model](../Handoff.lean)

**A worker can save most of the allocation volume just by asking for
less space.** Moving the buffer also removes most allocation calls.
Neither was a consistent win on latency, so these remain experiments.

## Separate the two decisions

The [first comparison](../README.md) changed both the size of the next
receive and who owns the bytes when that receive would wait. This time
we kept the copy and changed only the receive size in the middle row.
Each [diagnostic build](../build.py) ran the same four requests with
331 confirmed suspensions. Every saved prefix, echo and pipelined GET
matched. The counters cover the whole worker visit.

| [Trace](observe.jsonl.gz) | Receive calls | Bytes copied at handoff | Heap bytes allocated | Allocation calls |
|---|---:|---:|---:|---:|
| Copy, ask for 8 KiB | 661 | 145,832 | 4,649,634 | 709 |
| Spare, fill existing space first | 670 | 145,832 | 515,606 | 647 |
| Bounded, same read rule and transfer when small enough | 677 | 69 | 116,918 | 69 |

Spare alone accounts for 91% of the reduction in bytes allocated and
10% of the reduction in calls. These shares depend on the order of
changes and the workload. The 256 one-byte pieces dominate. On the
two long fields alone, Spare cut allocation from 191,528 to 128,732
bytes but increased allocation calls from 25 to 28 and receive calls
from 12 to 18. Bounded used 72,438 bytes, 21 allocations and 20 receives.

## The missing premise

Bounded transfers a buffer if its visible capacity is at most
`max(64, 2 × length)`. Otherwise it copies the prefix into a fresh
buffer. It looked as if we would never have to copy twice. Once the
buffer fills, we ask for at most its present size in new bytes.
[Bytes.reserve](https://github.com/anomalyco/blood/blob/e7dca729/std/bytes.blood#L154-L194)
can meet that request with one doubling.

But the requested size and the size we get can differ. Look at the
[second visit after a 65-byte cut](classes.jsonl.gz).

| Step | Bounded | Rounded |
|---|---:|---:|
| Capacity visible after copying 65 bytes | 65 | 128 |
| [Backing class](https://github.com/anomalyco/blood/blob/e7dca729/std/rt/buf.blood#L2673-L2698) inferred from the allocator | 96 | 128 |
| Next receive asks for | 65 | 63 |
| Reserve target | 130 | 128 |
| Visible capacity after receiving one byte | 192 | 128 |
| At 66 bytes the limit is 132 | Copy 66 | Transfer |

The [growth path](https://github.com/anomalyco/blood/blob/e7dca729/compiler/llvm/buf/resize.blood#L269-L283)
can double the **backing** capacity. In the first experiment above,
using only the reserve target mispredicts 251 of 975 first reservations
where we saw exactly one read and a final probe. Looking only at the
probe hid this. [Replay](../report.py) now checks both capacities
in those visits. Longer visits expose only the final growth and
aggregate counts for intermediate reads.

[Lean](../Handoff.lean) proves the original argument under exact
growth. `class96SecondCopy` shows how that premise can fail. Rounded
explicitly allocates the smallest power of two covering the prefix,
at least 64 bytes, and transfers only powers of two within the limit.
`noSecondCopyRounded` proves that after this compaction any finite
sequence of allowed receives on the same unfinished head preserves
the transfer condition, even if a reservation gets no bytes. This
assumes powers of two have exact backing in the modeled range, growth
follows the model, storage succeeds and arithmetic fits. It says
nothing about an arbitrary inherited buffer, compiler correctness,
allocation during growth or the cost of completing a request.

## Change just the first split

We paused the same 161-byte prefix at 64, 65, 95, 96, 97, 127, 128
or 129 bytes, then waited for a handoff after each remaining byte.
Each run finished with the body and another GET. At 65, 97 and 129,
Bounded copied 31, 31 and 33 times respectively. Rounded copied once
for each of the eight splits.

| 495 suspensions each | Copies | Copied bytes | Allocations | Heap bytes allocated |
|---|---:|---:|---:|---:|
| Bounded | 100 | 11,247 | 248 | 111,744 |
| Rounded | 8 | 801 | 64 | 72,032 |

Rounded kept more visible capacity at 200 of 495 matched suspensions.
At 95 and 96 bytes it allocated 8,992 bytes per run against 8,896.
The extra room has a price. Reviewer `dispatch_review` independently
checked the Lean file and replayed all 990 suspensions. The
[tests](../test_handoff.py) substitute the plausible 130-byte result
and require replay to reject it.

## Does another client wait longer?

We repeated the [same eight-round schedule](../README.md#what-happened-to-other-clients)
twice, once with Spare and once with Rounded. Each series reused the
same plain Copy, Repeat, Bounded and load binaries. Copy and Repeat
are two launches of the same build. Each cell below gives median
**server CPU µs per reply / worst probe per launch in ms / PSS after
the first byte in KiB**. The load driver logs fan-out and actual
pause separately. TCP can combine these writes.

| 160 fragmented POSTs | Copy | Repeat | Spare or Rounded | Bounded |
|---|---:|---:|---:|---:|
| [Spare, shared](fragments.jsonl.gz) | 251 / 2.62 / 2062 | 214 / 2.10 / 2070 | 212 / 2.85 / 2075 | 236 / 3.09 / 2069 |
| [Spare, separate](fragments-apart.jsonl.gz) | 163 / 2.07 / 2061 | 172 / 2.25 / 2063 | 177 / 2.35 / 2061 | 169 / 1.84 / 2057 |
| [Rounded, shared](rounded/fragments.jsonl.gz) | 191 / 2.69 / 2074 | 203 / 2.15 / 2078 | 194 / 3.99 / 2070 | 241 / 14.31 / 2072 |
| [Rounded, separate](rounded/fragments-apart.jsonl.gz) | 173 / 1.65 / 2060 | 177 / 2.22 / 2063 | 176 / 1.94 / 2066 | 203 / 6.73 / 2066 |

All 8,448 probes finished below one second. The slowest took 59.2 ms.
All 40,960 final replies matched. The same Bounded binary on separate
CPUs had median worst probes of 5.06 ms previously, then 1.84 and
6.73 ms. Rounded exceeded both controls in six of eight shared rounds.
Its median PSS after the long prefix on separate CPUs was 3,450 KiB,
against 2,943 and 3,014 KiB. PSS includes the entire process.

All 5,120,000 measured prompt GETs passed. Cells show median **server
CPU µs per GET / client p99 µs / GET per second**.

| Four prompt senders | Copy | Repeat | Spare or Rounded | Bounded |
|---|---:|---:|---:|---:|
| [Spare, shared](prompt.jsonl.gz) | 10.17 / 264 / 69,295 | 10.06 / 237 / 69,477 | 9.76 / 229 / 72,642 | 10.48 / 222 / 70,970 |
| [Spare, separate](prompt-apart.jsonl.gz) | 8.00 / 174 / 93,573 | 8.67 / 190 / 89,195 | 7.97 / 169 / 95,157 | 8.12 / 175 / 94,609 |
| [Rounded, shared](rounded/prompt.jsonl.gz) | 9.75 / 237 / 73,375 | 9.31 / 253 / 72,527 | 9.81 / 242 / 72,727 | 9.79 / 231 / 70,906 |
| [Rounded, separate](rounded/prompt-apart.jsonl.gz) | 8.40 / 175 / 96,645 | 8.53 / 186 / 92,090 | 8.47 / 175 / 94,065 | 8.53 / 189 / 92,608 |

These timings use [a1b4e4ad](https://github.com/davidfowl/wirelab/tree/a1b4e4ad)
for comparison with the earlier run. On [61ffac65](https://github.com/davidfowl/wirelab/tree/61ffac65)
a worker can stay for 5 ms after a large reply. We [checked](after-large.txt)
each policy separately there. After 64 KiB we waited 0, 2 or 20 ms,
sent each possible nonempty proper prefix of a small GET, waited
20 ms, then sent the rest and a pipelined large GET. All 420 exchanges
and the [large reply guards](../../../library/large_replies.py) passed.
The delays exercise scheduling opportunities without proving which
worker ran. The [next comparison](../after_reply/) measures it on that revision.

## Repeat

Use the [same tools and private loopback](../README.md#repeat).
The diagnostic extends the original event with receive count, total
space offered, starting length, starting capacity, first offer, final
capacity before the probe and final offer. Only numbers and build
identities are archived. The driver compares actual bytes live.

```bash
source env.sh
m=tests.server.partial_heads
python -B -m unittest "$m.test_handoff"
python -B -m "$m.report" --size

out=$(mktemp -d)
mkdir "$out/rounded"
python -B -m "$m.client" "$out/load"
for mode in plain checked; do
    flags=(--size)
    if [[ $mode == checked ]]; then flags+=(--trace); fi
    python -B -m "$m.build" "$out/$mode" "${flags[@]}"
    python -B -m "$m.build" "$out/$mode" "${flags[@]}" --only rounded
done
net() { python tools/netns.py taskset -c "$@"; }
for p in copy spare bounded rounded; do
    BLOOD_EXAMPLE="$out/plain/$p" net 0,1 python -B -m tests.library.slow_heads blood
done
net 0,1 python -B -m "$m.observe" "$out" --size > "$out/observe.jsonl"
net 0,1 python -B -m "$m.observe" "$out" --classes > "$out/classes.jsonl"
for run in size rounded; do
    dest=$out
    if [[ $run == rounded ]]; then dest=$out/rounded; fi
    for c in fragments prompt; do
        net 0,1 python -B -m "$m.run" "$out" "$c" "--$run" > "$dest/$c.jsonl"
    done
    for c in fragments prompt; do
        net 0 python -B -m "$m.run" "$out" "$c" "--$run" --apart > "$dest/$c-apart.jsonl"
    done
done
python -B -m "$m.report" "$out" --size
python -B -m "$m.after_large" "$out/store" --build
net 0,1 python -B -m "$m.after_large" "$out/store"
```
