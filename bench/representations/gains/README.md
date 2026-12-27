# What can the same endpoint do with less storage?

[Issue #315](https://github.com/davidfowl/wirelab/issues/315) holds the
[consumer](../specialize/) fixed. Both builds use the same registration,
policy, handler and response writer API. The fixtures still live outside
the library. There is no new public switch or cache for arbitrary input.

* [C#](csharp/) shares the literal for exactly `/` after validation. Two
  isolated trials saved 24 B per root parse and 29–41% of parser CPU.
  Other targets still need their original spelling. The compiled method
  grew by 52 B. The earlier status-prefix trial did not justify a writer change.
* [Blood](blood/) owns one value for a single-valued field. Missing fields
  leave the slot empty and a duplicate saturates the count at two. This saves
  one 264 B vector allocation for a present line, including an empty value.
  The slot takes space even on a miss. A tagged borrow keeps both copied
  views within 64 B. Repeated fields still keep their order.
* [Rattle](../../../src/rattle/src/message.rs) visits contiguous field lines
  before advancing the reader. It normalizes names in a 32 B array and
  reuses a vector for larger names. A fragmented line and a long name can
  need both scratch buffers. Selected data that outlive the visit still
  need an owner. The field checks, limits and trailer separation apply to
  both paths. The tables here use rustc compatibility builds.
  [Native Rattle](native/) passed the server and representation checks
  on both revisions. The selected 4 KiB case used less CPU in both longer
  runs. Small-field and mixed results depended on the schedule.

## Loopback results

The most repeatable result was that a contiguous 4 KiB field cost
4,122 fewer allocated bytes in the Rattle compatibility build whether
the endpoint read the value or ignored it. The worker change raised
the total allocation in both builds. On the earlier baseline the ignored
field went from 4,601 to 479 B per exchange. Current totals are below.
The .NET small GET saved 22 B on the first run and 3 B on the last.
Neither runtime counter isolates the cost of the parser.

These are the [current](current/) separate-core samples against
[fc62fa15](https://github.com/davidfowl/wirelab/tree/fc62fa15).
CPU, RSS, p99 and allocation columns show medians before → after.
The percent column takes the median of the six **within-pair** changes.
It can differ in sign from the ratio of medians. Dash means unmeasured.

| Server and case | CPU µs | Paired CPU | RSS KiB | p99 µs | Allocated B/exchange |
|---|---:|---:|---:|---:|---:|
| C# small | 78.5 → 75.9 | +3.3% | 47600 → 47356 | 395 → 449 | 278 → 275 |
| C# wide | 90.2 → 78.1 | −12.0% | 47610 → 47382 | 642 → 484 | 281 → 259 |
| C# one | 76.4 → 98.8 | +25.7% | 47594 → 47452 | 264 → 955 | 547 → 545 |
| C# mixed | 80.0 → 57.5 | −18.9% | 47624 → 47434 | 1411 → 550 | — |
| Blood one | 18.7 → 19.0 | −0.2% | 2494 → 2496 | 175 → 190 | — |
| Blood large | 26.2 → 27.7 | +5.5% | 2494 → 2496 | 201 → 214 | — |
| Blood mixed | 31.8 → 27.0 | −10.3% | 2528 → 2518 | 595 → 403 | — |
| rustc wide | 34.5 → 43.6 | +15.8% | 1660 → 1628 | 406 → 590 | 17078 → 12956 |
| rustc one | 20.0 → 30.3 | +67.6% | 1660 → 1628 | 328 → 776 | 577 → 526 |
| rustc large | 30.4 → 37.1 | +11.2% | 1666 → 1630 | 340 → 514 | 21080 → 16958 |
| rustc mixed | 27.7 → 37.2 | +35.4% | 1668 → 1676 | 508 → 1138 | — |

## Control for timing drift

Two listeners share CPU 4 with the client. Each answers a burst of
eight connections (512 exchanges) before the client changes ports in
an ABBA order, four cycles per case. Each of six pairs swaps the ports
and rotates the workloads. The server CPU clock runs for its own bursts.
In the [identical-build control](current/identical/) both labels execute
the baseline. The [interleaved comparison](current/interleaved/) uses
the same two builds as the separate-core run. This control measures
noise under this schedule only.

| Case | Identical CPU | Patched CPU | Lower CPU pairs | Patched p99 |
|---|---:|---:|---:|---:|
| C# small | +0.9% | −1.1% | 4/6 | −1.6% |
| C# one | +0.4% | +1.3% | 2/6 | −2.6% |
| C# mixed | +0.5% | −0.9% | 4/6 | +4.1% |
| Blood one | 0.0% | −2.1% | 6/6 | 0.0% |
| Blood large | +0.1% | 0.0% | 3/6 | +0.1% |
| Blood mixed | −0.2% | −1.9% | 5/6 | −4.1% |
| rustc one | −3.0% | −0.9% | 4/6 | −1.0% |
| rustc large | +2.2% | −4.3% | 6/6 | −2.8% |
| rustc mixed | −0.4% | −1.1% | 4/6 | +2.4% |

The clearest CPU signals on this schedule are Blood with a 16 B value
and rustc with a 4 KiB value. Treat small differences cautiously. Even
the identical C# large case came out 2.4% lower in the second column
of the raw comparison, winning all six pairs. The C# parser savings are
small relative to the cost of a complete exchange.

## What changed between runs?

The first [C#](csharp.csv), [Blood](blood.csv) and [rustc](rust.csv)
captures compare [b0d40b83](https://github.com/davidfowl/wirelab/tree/b0d40b83)
with the same server sources plus this patch. The intervening changes up
to 1fa7ae83 did not alter the measured servers. Each sample covers 4,096
exchanges with client and server on logical CPUs 3 and 4. The [repeat](repeat/)
uses 12,288 exchanges on **one** logical CPU for both processes. Its six
cases test sensitivity to scheduling. The [last run](current/) uses 8,192
exchanges on separate CPUs after [#291](https://github.com/davidfowl/wirelab/issues/291)
changed Rattle's workers. Both sides of that run include the worker change.
Compare each build with its own baseline.

| Median paired CPU change | First | Repeat |
|---|---:|---:|
| C# small GET | −3.9% | +4.9% |
| C# mixed | +5.9% | +17.7% |
| Blood 16 B selected | +1.1% | −6.2% |
| Blood mixed | +18.7% | +6.2% |
| rustc 4 KiB selected | −11.1% | −14.2% |
| rustc mixed | −4.7% | −16.6% |

The first C# single-field sample used more CPU in six pairs, even though
that request uses a non-root target. Blood's first fixed echo cost 34.3%
more CPU and its repeat cost 6.6% less. For rustc the first mixed p99
rose 20.5% and the repeat fell 26.0%. The shared host was also building a
compiler on other CPUs. Frequency, load and scheduling were uncontrolled.
These data support a narrower claim about allocations. Use dedicated
hardware and sustained concurrency before
estimating capacity or promising lower tail latency.

## Method

Each of six pairs alternates build order. Each server process warms with
1,024 exchanges per case, then serves the cases in a rotated order. Each
connection carries 64 checked responses. The client verifies status, body,
length, Date, trailer observation where applicable, connection policy
and EOF and compares normalized signatures. Serial timings include socket
setup on the first request of each connection. Pipeline latency starts
at batch submission and ends at each checked reply.

* `small`, `wide` and `many` are GET / with no extra field, one ignored
  4 KiB X-Trace or 32 ignored 16 B X-Trace lines.
* `absent` posts to /optional without the field. `one` and `large` post
  to /single with 16 B and 4 KiB respectively. `fixed` and `echo` post
  two ordered values to /echo using fixed length and chunked bodies.
  Only the latter sends a trailer.
* `mixed` distributes those eight workloads evenly by connection across
  two client threads. `pipeline` submits small GETs in groups of 16.
  `split` sends a GET with four 1 KiB names in two writes. TCP can coalesce
  those writes. The [input tests](../../../src/rattle/checks/representations.rs)
  control actual read boundaries.

CPU is server process time per completed exchange. RSS and private dirty
are Linux process snapshots after a case in a warm server. They include
earlier cases and runtime overhead. They do not measure retained request
objects. [First](alloc.csv) and [last](current/alloc.csv) allocation runs
use separate instrumented copies. Each takes two samples of 4,096 complete
dispatch-to-dispatch intervals after 1,024 warmups. The .NET counter includes
asynchronous background allocations. The rustc allocator counts requested
bytes. Blood allocation data come from the separate native component probe.
All three servers have end-to-end process memory measurements.

Linux x86-64, shared AMD EPYC 9V74, .NET SDK 11.0.101 / runtime 11.0.1,
Release, server GC, two logical processors reported to .NET, tiering off.
Blood 0.0.19 and rustc 1.101.0 with `-O`.

## Reproduce

Start in the candidate checkout with the repository toolchains.
Choose available CPUs and reserve loopback ports for the drivers.
Use a fresh output directory per comparison. For the first two runs use
a sibling checkout of b0d40b83 and apply the three server changes to
that baseline for the candidate. For the last run use fc62fa15 and the
corresponding candidate. The same build and checks apply to both pairs.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
base=../gains-base
out=$(mktemp -d)
m=bench.representations
python -B -m "$m.gains.build" "$base" "$out"
python -B -m "$m.gains.build" "$base" "$out" --mode meter
for version in before after; do
    python -B -m "$m.specialize.check" "$out/$version" csharp blood rust
done
python -B -m "$m.paths.check" "$out" csharp blood rust
taskset -c 2 python -B -m "$m.storage.run" --alloc "$out/meter" > "$out/alloc.csv"
# First pair of revisions
mkdir -p "$out/repeat"
for engine in rust blood csharp; do
    taskset -c 3 python -B -m "$m.gains.run" "$out" "$engine" --server-cpu 4 > "$out/$engine.csv"
done
for engine in blood rust csharp; do
    taskset -c 4 python -B -m "$m.gains.run" "$out" "$engine" --rounds 192 \
        --cases small one large fixed mixed pipeline > "$out/repeat/$engine.csv"
done
# With the second pair built and checked in a new $out
for engine in rust blood csharp; do
    taskset -c 3 python -B -m "$m.gains.run" "$out" "$engine" --server-cpu 4 \
        --rounds 128 --cases small wide one large mixed > "$out/$engine.csv"
done
mkdir -p "$out"/{identical,interleaved}
for engine in rust blood csharp; do
    taskset -c 4 python -B -m "$m.gains.control" "$out" "$engine" --identical > "$out/identical/$engine.csv"
    taskset -c 4 python -B -m "$m.gains.control" "$out" "$engine" > "$out/interleaved/$engine.csv"
done
# Validate and summarize the checked-in captures
python -B -m "$m.gains.report"
```
