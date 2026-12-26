# Do small responses suspend the pooled write method?

[WireLab #209](https://github.com/davidfowl/wirelab/issues/209) extends the
[reader observation](../pool-observation/) to
[ResponseDeadline.WriteAsync](../../../src/csharp/HttpResponseBody.cs).
Across three captures, **none of 3,840 three-byte replies registered a
continuation here**. There was no suspended state machine for this builder
to reuse on that path. The result leaves the [CPU question](https://github.com/davidfowl/wirelab/issues/5)
open. It says nothing about synchronous overhead, reads or other methods.

## What happened on larger responses?

The [writer](../../../src/csharp/Application.cs) combines the three-byte
body with its head. For 64 KiB it writes the head and body separately.
None of the 3,840 standalone heads suspended. The table counts the
separate 64 KiB writes only. Each row covers 640 writes across 16 processes.

| Capture | Builder | Suspended | Repeated reference | Changed thread | Both |
|---|---|---:|---:|---:|---:|
| [First](first.jsonl) | Pooled | 635 | 478 | 358 | 248 |
| First | Unpooled | 635 | 0 | 385 | 0 |
| [Repeat](repeat.jsonl) | Pooled | 636 | 468 | 399 | 289 |
| Repeat | Unpooled | 637 | 0 | 436 | 0 |
| [Independent](independent.jsonl) | Pooled | 639 | 478 | 351 | 255 |
| Independent | Unpooled | 638 | 0 | 361 | 0 |

Of 1,910 pooled suspensions, 1,424 reused a previously observed reference.
Of 1,108 that completed on another managed thread, 792 reused a reference.
The thread comparison is between entry and completion of the current call.
It cannot identify where the previous use ended or which runtime cache
provided the object.

A client delay was unnecessary to induce suspension here. With prompt reads,
316, 316 and 319 of 320 pooled large writes suspended. Delaying reads by
8 ms gave 319, 320 and 320 respectively. Socket buffers were deliberately small.
This does not estimate the frequency with production socket defaults.

## Experiment

[The runner](run.py) builds two disposable copies from 4a557ff with .NET
SDK 11.0.101 on Linux. It replaces only the deadline method's builder
attribute and inserts one length observation before the first check.
Both libraries include the [observer](Builders.cs.in). Only the inner
builder changes. Each pair runs the same consumer DLL. Reviewer `observer_review`
reproduced both saved reports from 53c091f. A third live capture on the
merged tree at 272af8b used `DOTNET_PROCESSOR_COUNT=2` and reproduced
all three binary hashes. The C# library source was unchanged.

Each launch starts a fresh process with one or four TCP connections on an
ephemeral loopback port. Both endpoints request 8,192-byte socket buffers
and enable TCP_NODELAY. Each client sends 16 sequential GETs, reading
immediately or delaying each read. Four rounds reverse workload order and
give each builder the first position twice per workload. [The consumer](Program.cs.in)
checks target sequence, status, Date, connection fields, length, every
payload byte, final EOF and server outcomes. Totals exclude no launches.

The observer counts a suspension on the first continuation registration.
Completion can race registration, so this gives no minimum waiting time.
This method has one await. The observer inspects the .NET 11 ValueTask backing
reference before consumption and compares identities in a shared weak
table. A repeated object counts only within one process. A thread-local
slot connects the write length to the initial synchronous method entry.
The suspended copies share a record with the original builder, so either
the first task inspection or completion can arrive first.

[Lean](Overlap.lean) proves when the migration and reuse counts admit a
nonnegative four-cell table. For example, seven migrations and six repeats
among ten suspensions require at least three joint events. An altered count
of two survives the two upper bounds alone. Replay instantiates the proof
for all 384 category records. It assumes faithful counters. It cannot
authenticate the DLLs or establish identity correspondence with the runtime.

## Reproduce

Run from the repository root with the project toolchain. The offline
tests include inconsistent overlap, dropped launches, changed hashes and
a Lean rejection that bypasses the Python check. Combined replay also
rejects identical records reused as a second capture or a change of binaries
between internally consistent runs. It cannot prove how the runs were made.

```bash
source env.sh
d=bench/dotnet/write-pool
python -B -m unittest discover -s "$d"
python -B "$d/run.py" --replay "$d"/{first,repeat,independent}.jsonl
```

For live runs use a new output directory outside the checkout. The host
denied network namespaces. Each launch binds only loopback on port zero.

```bash
out=$(mktemp -d)
python -B "$d/run.py" --capture "$out/first.jsonl"
python -B "$d/run.py" --capture "$out/repeat.jsonl"
```

The head and body lines show calls, suspensions, await registrations,
thread changes, repeated references, joint events and errors, in that order.
The other lines give medians across four launches. Client throughput covers
the interval from start release to client completion. The nearest-rank p99
is the maximum of 16 or 64 observations and includes the requested delay.
Process CPU and managed allocations include both endpoints through server
completion. Peak working set includes setup. These short cold runs include
reflection, locks, instrumentation and concurrent compiler load. They
cannot isolate allocation savings or support a speed comparison.
