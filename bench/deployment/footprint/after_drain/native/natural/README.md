# Do closed sockets survive the next burst?

**On both stock .NET 11 builds, all 741 socket objects from the first
burst survived when the listener had 1,024 slots.** The listener had
already handled another 131,336 GETs and recorded a generation 2
collection. With eight slots, every object from that first burst was
gone. At most eight clients were connected at once in either case.

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[First 32 runs](bursts.jsonl) · [512-slot check](#can-we-predict-a-partial-result) · [Replay](report.py) ·
[Earlier forced collections](../) · [Reproduce](#reproduce)

## What changed when the server did more work?

We followed the same 741 objects in each process. One installed a
three-byte value with a PUT. Then 185 groups of four clients each
read it twice and disconnected. The table counts how many of those
741 weak references still had a target. A wave is 2,048 GETs on four
new connections plus one GET on each of four persistent connections.

| Slots | Build | One second idle | After 1 wave | After 16 waves | After 64 waves and drain |
| ---: | --- | ---: | ---: | ---: | ---: |
| 8 | Stock | 192–262 | 192–262 | 0 | 0 |
| 8 | Local cleared | 180–273 | 180–273 | 0 | 0 |
| 1,024 | Stock | 741 | 741 | 741 | 741 |
| 1,024 | Local cleared | 464–508 | 0 | 0 | 0 |

No target disappeared and no GC count advanced during any of the
16 idle intervals we sampled. At 1,024 slots the first wave advanced
the collection counts from (1, 0, 0) to (2, 1, 0) for generations
0, 1 and 2. By wave 16 the counts were (4, 2, 1) in all eight detailed
runs. Stock still had every original target. Initializing the
[local variable](../../clear.patch) let the entire first group go by
the first wave. These are observation intervals. We cannot identify
the exact collection that reclaimed each object.

### Why count identities?

With eight slots a new connection soon replaces the previous one
on the same slot. With 1,024 slots all 1,001 assignments landed on
different slots in these runs. The [Lean model](../Slots.lean) and
a separate Python implementation selected the last assignment per
slot from each recorded prefix. We removed the four active clients
from both sets when counting disconnected peers.

Now count **all** tracked sockets when the listener has no clients.
The final control requests two full collections only after recording
the natural result.

| Slots | Build | Natural drain | After control | Generation 2 collections before control |
| ---: | --- | ---: | ---: | ---: |
| 8 | Stock | 72–86 | 8 | 0 |
| 8 | Local cleared | 68–84 | 0 | 0 |
| 1,024 | Stock | 1,001 | 1,001 | 1 |
| 1,024 | Local cleared | 16–28 | 0–1 | 1 |

The final stock targets matched the model in all 16 runs. At eight
slots they were the four persistent peers and the four from the last
wave. One changed JIT run kept ordinal 744, one of the persistent
peers. Weak handles cannot tell us which reference kept it alive.
Only the [direct JIT frame walk](../../#what-does-vigil-establish)
supplies that evidence for Vigil. The model bounds references from
slots. It does not bound the number of objects awaiting collection.

**Keep the shipping code unchanged.** Shrinking the slot budget also
reduces admission capacity. The initialized local missed the
[ordinary CPU target](../#what-did-the-change-cost). This run measures
object survival in instrumented processes. It gives no new estimate
of production memory, CPU cost or the cost of 1,000 simultaneous peers.

## Did the observer change the result?

Each of two orders covers two slot budgets, JIT and Native AOT, stock
and changed builds, and two sampling schedules. The second order
reverses the first. The full schedule takes nine snapshots. The other
takes just the final three, beginning with wave 64. Earlier columns
in the first table therefore cover four launches per row, and drain
columns cover eight.

- The first group's exact survival mask at drain agreed in all 16
  pairs. Total survivors differed in nine pairs and GC counts in five.
  By drain, the more frequently sampled process had allocated 59,920
  to 320,984 more bytes per pair. Other process activity contributes.
- Collection counts stayed constant across each of 192 scans.
  Sampling itself allocates. Both schedules record every accept, so
  neither removes all effects of instrumentation.
- Each of 96 active samples had four established peers and the same
  four target ordinals (741–744). All four served another GET on their
  original connections after the last scan with clients present.
  None of the 32 masks changed between that scan and natural drain.

The [driver](capture.py) checks all 4,250,112 GET responses. Each
load connection serves 512 requests and each persistent connection
serves 66, within the existing 1,000-request limit. Every process
reaches graceful stop. Reviewer `admission_gap_reviewer` independently
replayed the archive from [a8c22720](https://github.com/davidfowl/wirelab/commit/a8c22720).
The [tests](test_report.py) include a swapped survivor with an unchanged
count and a slot reused between observations while its client is active.

## Can we predict a partial result?

With eight slots the first group vanished. With 1,024 the stock build
kept it all. Before trying 512 slots we [posted a prediction](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8141757356).
If the first 741 connections use all 512 slots and the next 260 use
260 distinct slots, exactly **512 − 260 = 252** of the original objects
should remain after the control.

All [eight additional stock launches](middle.jsonl) met both conditions.
In every run, after the control, the original survivors were precisely
ordinals 489–740. The other 260 were ordinals 741–1,000. Lean selected
the same identities using the recorded slot order. Neither FIFO service
nor the order across slots is a guarantee of the library.

| Stock at 512 slots | Original objects still visible | Total objects still visible |
| --- | ---: | ---: |
| Before the forced control | 256–476 | 516–736 |
| After the forced control | 252 | 512 |

At natural drain, the original identities differed in three of four
pairs with different scan frequencies. Even with one or two generation
2 collections on record, **4–224 additional objects** survived until
the control. A count taken at an arbitrary time cannot tell us how
many direct references a suspended accept holds. These eight launches
add 1,062,528 checked GETs. They are reported separately from the
32-run comparison above. Reviewer `admission_gap_reviewer` confirmed both
archives against the original captures and replayed [60eac175](https://github.com/davidfowl/wirelab/commit/60eac175)
from a fresh extraction.

## Reproduce

Use the [indexed build prerequisites](../#reproduce) from the repository
root. The archive matches the earlier binary digests. For new captures
check the digests against the actual build directory. Use a network
namespace where available. This host used the loopback port lock.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=4
umask 077
ulimit -c 0
d=bench/deployment/footprint/after_drain/native
m=bench.deployment.footprint.after_drain.native.natural

# Replay and check the archived observations.
python -B -m "$m.report"
python -B -m unittest "$m.test_report"

# Reuse the earlier indexed pair or build a new one as shown here.
work=$(mktemp -d)
bash "$d/build.sh" "$work/pair"
bash "$d/indexed.sh" "$work/pair"
taskset -c 0-3 python -B -m "$m.capture" "$work/pair/indexed" "$work/bursts.jsonl"
python -B -m "$m.report" "$work/bursts.jsonl" "$work/pair/indexed"

# Separate 512-slot prediction check, stock only.
taskset -c 0-3 python -B -m "$m.capture" "$work/pair/indexed" "$work/middle.jsonl" --middle
python -B -m "$m.report" "$work/middle.jsonl" "$work/pair/indexed" --middle
```
