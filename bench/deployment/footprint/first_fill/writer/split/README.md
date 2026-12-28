# Which C# change saved 104 bytes per GET?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Trials](trials.jsonl) · [Allocation probes](probe.jsonl) ·
[Original criteria](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8136459512)

**The first read accounts for the allocation saving.** Across the
16 probes the builds with the inlined read allocated 304.97–306.57
bytes per GET. With the original read both writers allocated
408.30–411.82. A smaller array rented from a pool can reduce the
[bytes returned and cleared](../growth/) without saving a new allocation.

**Only the combined build passed both checks at both sender counts in
this run.** Keep it experimental. The [previous run](../growth/) using
the same binaries missed the memory requirement. We saw similar jumps
in stock, read-only and writer-only processes here. The two experiments
cannot identify what occupied those extra pages.

| Senders | Change | Server CPU/GET | End PSS | Below both on PSS | Scheduled p99 |
| ---: | --- | ---: | ---: | ---: | ---: |
| 4 | Read | +0.50% | −4.05% | 5/6 | +23.71% |
| 4 | Writer | −0.96% | −0.61% | 4/6 | +16.31% |
| 4 | Both | −5.13% | −4.70% | 6/6 | −17.54% |
| 1,000 | Read | −0.34% | −8.05% | 6/6 | +1.05% |
| 1,000 | Writer | −4.76% | −4.70% | 4/6 | +18.09% |
| 1,000 | Both | −6.60% | −9.35% | 6/6 | −33.26% |

Each percentage is the median of six changes against the mean of the
two stock processes in the same round. CPU must be no higher in that
median. End PSS must beat both controls in every round. Holding the
inlined read constant, adding the writer changed paired CPU by −8.84%
and −5.41% at four and 1,000 senders. The corresponding PSS changes
were −0.65% and −0.97%. Even the identical stock builds differed by
up to 13.22% and 29.46% of their mean CPU. Six rounds cannot establish
a reliable speed ranking.

## What did each process cost?

All **6,912,000 timed GETs** and **1,536,000 probe GETs** matched.
Medians of six timed launches per row. Exchange starts at the request
write. Scheduled latency includes waiting for the driver to begin
the wave and for that request to get its turn. Late counts waves where
the last reply missed the next 50 ms target. No CPU throttling was
recorded in the shared cgroup.

| Senders | Build | Idle → end MiB | Server / client µs per GET | GET/s | Exchange / scheduled p99 ms | Late of 576 |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 4 | stock | 4.60 → 15.14 | 11.46 / 11.97 | 20,162 | 0.25 / 25.74 | 4 |
| 4 | repeat | 4.57 → 15.10 | 11.18 / 12.06 | 20,153 | 0.25 / 20.27 | 4 |
| 4 | read | 4.56 → 14.50 | 12.05 / 13.25 | 20,156 | 0.28 / 33.64 | 7 |
| 4 | writer | 4.53 → 15.02 | 11.36 / 12.50 | 20,151 | 0.26 / 34.20 | 4 |
| 4 | both | 4.58 → 14.40 | 10.86 / 12.06 | 20,152 | 0.25 / 22.30 | 1 |
| 4 | nginx | 8.17 → 8.75 | 18.80 / 18.13 | 20,125 | 0.36 / 39.73 | 8 |
| 1,000 | stock | 4.59 → 15.23 | 11.36 / 15.41 | 20,137 | 13.90 / 29.66 | 4 |
| 1,000 | repeat | 4.58 → 16.43 | 12.09 / 15.89 | 20,146 | 19.23 / 51.60 | 10 |
| 1,000 | read | 4.56 → 14.54 | 11.84 / 16.62 | 20,149 | 16.99 / 44.97 | 5 |
| 1,000 | writer | 4.59 → 15.08 | 11.52 / 16.26 | 20,145 | 18.35 / 45.65 | 7 |
| 1,000 | both | 4.56 → 14.38 | 10.97 / 15.87 | 20,141 | 16.78 / 27.08 | 4 |
| 1,000 | nginx | 8.17 → 8.77 | 17.68 / 19.42 | 20,126 | 20.61 / 50.09 | 7 |

In round two at 1,000 senders, scheduled p99 for the combined build
rose **155.69%** against the two controls. The median hides that
reversal. End PSS was also higher than nginx in every combined run.
The next comparison should keep processes alive through repeated
groups of connections and measure how much memory remains at idle.

Lean agreed with all 8,448 wave decisions and the CPU and memory
results for all six comparisons. Codex reviewer `admission_gap_reviewer`
independently recounted the 88 launches and checked all 14 hashes.
The second count used the same captures.
## The helper can be right when the caller is wrong

A buffered response has two decisions. The caller supplies the number
of bytes still available. The selector decides whether to append the
body to the head or send the original slice separately. A correct
selector can make the wrong choice if the caller supplies the wrong
number.

| Persistent head | Body | Budget | Supplied space with a small first array | Decision |
| ---: | ---: | ---: | ---: | --- |
| 78 | 8,114 | 8,192 | 8,114 | Combine |
| 78 | 8,114 | 8,191 | 8,113 | Separate |

[BodyWrite.lean](../../../../../../lean/BodyWrite.lean) checks the
compiled selector for **any** supplied space. In the [altered
assembly](caller.py) we reduced the caller's budget by one byte.
The selector's IL stayed identical. [Caller.lean](Caller.lean)
recognizes the actual instructions computing the last argument and
the selector call, including the repeated output field token, signed
subtraction and integer maximum. Only the original 8,192-byte budget
passes the small-writer rule.

For an ordinary output array with `count ≤ capacity ≤ 8192`, the
extra computation supplies exactly the remaining room of an 8 KiB
array. The proof covers every body length, plan and chunk flag at
this call. It uses [the existing arithmetic](../../../../../csharp/idle_buffers/capacity/Capacity.lean)
and the compiled selector. A separate theorem shows the 8,114-byte
exact fit that the altered caller loses. The [response contract](../../../../../../src/rattle/outbound/src/lib.rt)
provides the clauses translated by the outbound checker.

The [stream check](../../../../../csharp/idle_buffers/capacity/Boundary.cs.in)
uses a closing response. The extra 19 bytes of `Connection: close`
move the exact fit to **8,095** body bytes. The altered build makes
two writes instead of one. A check of response content alone could
miss that difference.

The [native checks](check.py) ran 535 EOF cuts per build with the
1 KiB body, including pipelined and sequential requests, and checked
the standard histories on each executable. The two first-read pairs
passed the compiled comparison and the EOF and head-path proofs. All
four managed libraries passed 20 stream boundary cases each.

The inspector resolves metadata and identifies the three values at
the call. We trust that translation, the IL interpretation, the
accessors, the pool, copying, the native compiler and the runtime.
This check does not verify the producer or generated-body paths,
array lifetimes, transport behavior, or performance. The
[separate first-read comparison](../../checked/#what-remains-trusted)
also has explicit assumptions.

## What changed?

The [first read](../../edit.py) moves the first awaited Fill into the
session loop. The [writer](../edit.py) starts with a 256-byte output
rent and preserves the 8 KiB opportunity to combine a buffered body
with its head. All four builds use zero-byte readiness, return the
buffers when the read suspends, and clear arrays on return. All use
the same 8 KiB input window.

| Label | Inlined first read | Smaller initial writer |
| --- | --- | --- |
| stock and repeat | No | No |
| read | Yes | No |
| writer | No | Yes |
| both | Yes | Yes |

The [build](build.sh) uses [e97c1911](https://github.com/davidfowl/wirelab/tree/e97c1911)
for each source copy. It takes the client, nginx, stock and combined
artifacts from the [earlier 1 KiB experiment](../growth/). That run
called the combined build `inline`. The [report](report.py) requires
all eight retained hashes to match. The other six files cover two new
native servers, their allocation probes and managed compiler inputs.

## Why six rounds?

For each sender count the [runner](run.py) uses a Williams design.
Read each row from left to right. A repeat launches the same stock
binary in a fresh process. Each label appears once in each column,
and each ordered pair of distinct labels appears once in adjacent
positions within the rows. The [test](test_report.py) checks both
properties. Transitions across rows and longer lasting effects remain
unbalanced. A second probe round reverses the first probe order.

| Round | First | Second | Third | Fourth | Fifth | Sixth |
| ---: | --- | --- | --- | --- | --- | --- |
| 1 | stock | read | nginx | writer | repeat | both |
| 2 | read | writer | stock | both | nginx | repeat |
| 3 | writer | both | read | repeat | stock | nginx |
| 4 | both | repeat | writer | nginx | read | stock |
| 5 | repeat | nginx | both | stock | writer | read |
| 6 | nginx | stock | repeat | read | both | writer |

The first sender count alternates by round. Every launch warms
1,000 persistent sockets. In the four-sender case each sender cycles
through 250 sockets. With 1,000 senders each owns one socket.
The [same client](../growth/client.sh) checks every byte of every
1,024-byte response in 96 waves at 50 ms intervals and exercises
every socket again after the sample. One launch uses a new process
and one group of connections. See the [repeated groups](../../paced/retained/)
for the cost of keeping the process alive longer.

Timing covers ordinary Linux x64 Native AOT servers on CPUs 0–3 and
the Go client on CPU 4, with a shared quota of four CPUs. The servers
return a buffered value from memory. Four-worker nginx serves a file.
The offered rate is about 20,000 GET/s on loopback. This measures CPU
and latency at that rate. Peak capacity and production traffic remain
open. End PSS is proportional resident process memory with the peers
still connected. Kernel socket memory is outside this figure.

## Reproduce

Run these from the repository root with the [same tools](../#reproduce).
To check the archived schedules, payload identities, hashes, wave
decisions and paired results, run the first block.

```bash
source env.sh
f=bench.deployment.footprint.first_fill.writer.split
python -B -m "$f.report"
python -B -m unittest "$f.test_report"
```

For new measurements, first run the [1 KiB commands](../growth/#reproduce)
and keep that output in `$large`. Reserve the host for timing. Use an
isolated loopback namespace where available. This host denied namespace
creation, so the fixed-port checks used the repository port lock.

```bash
set -e
export DOTNET_PROCESSOR_COUNT=4
split=$(mktemp -d)
bash bench/deployment/footprint/first_fill/writer/split/build.sh "$large" "$split"
taskset -c 0-3 python -B -m "$f.run" "$split" probe
taskset -c 0-3 python -B -m "$f.run" "$split" trials
python -B -m "$f.report" "$split" "$large" --live
dotnet build verification/inspect -c Release --disable-build-servers
python -B -m "$f.check" "$split"
python -B -m "$f.caller" "$split"
```
