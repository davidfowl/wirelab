# Does .NET 11 runtime async help this server?

**Yes. The C# server and client are now compiled with it.** In eight
rounds on a quiet host the server used less CPU per GET with both
settings at 1 and at 16 connections. It is not better at everything. At
16 connections with inline completions it served about 6% fewer requests
per second and its p99 rose.

| Connections | Inline | Server CPU, generated | Server CPU, runtime async | Rounds with less CPU | Requests per second | p99, µs |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | off | 135.0 | 127.6 | 7 of 8 | 10,916 to 11,485 | 217 to 208 |
| 1 | on | 56.1 | 51.9 | 8 of 8 | 13,514 to 13,945 | 189 to 191 |
| 16 | off | 27.4 | 23.4 | 8 of 8 | 57,458 to 64,614 | 826 to 788 |
| 16 | on | 18.3 | 16.5 | 8 of 8 | 100,719 to 95,069 | 576 to 747 |

CPU is the median in µs per checked response from the
[128 samples](repeat.jsonl). Each change goes from generated state
machines to runtime async with the pooling annotations removed.

**The feature is still a preview.** [Microsoft says so](https://github.com/dotnet/docs/blob/25862682b8bbf636580ab70f6b28eb39bac8b08a/docs/csharp/asynchronous-programming/runtime-async.md#L19-L34),
although .NET 11's own libraries are built with it. The project owner chose
to use it anyway, replacing the earlier decision here to wait. To go back,
remove `Features` from the two project files. The proof extractors read
runtime async bodies, so they would need their earlier versions too.

**The pooling annotations have no effect.** With the flag on, all 55
async methods in the library are runtime async whether or not they name
a builder. The hybrid and runtime builds have the same instructions in
all 11 methods we compared. So the gap between those two rows below is
noise, and the rows are a control for each other.

**It schedules some continuations differently.** This only shows when the
caller has a `SynchronizationContext`. Take a gate completed with
`RunContinuationsAsynchronously`. A method that awaits its `Task` property
now reaches the context through the thread pool, one step later. A method
that awaits a stored task is posted directly, as before. The
[startup gate](../../../src/csharp/Server.cs) now awaits a stored task.
Our seeded listener schedules found this. With the property they failed
on the first seed. The pooling builders also posted each inner await to
the context. Those posts are gone, in this build and in the unpooled one.

## The first run separated the two changes

The [original experiment](https://github.com/davidfowl/wirelab/issues/283)
enabled runtime async and removed pooling annotations together. It saw
lower CPU with both socket settings at 16 connections. We varied them
independently in disposable copies of [80c1d4a6](https://github.com/davidfowl/wirelab/tree/80c1d4a6).
The public library and direct fixture use the same settings within a row.

| Build | Compiler flag | Ten pooling annotations | 1 lane, off | 1 lane, on | 16 lanes, off | 16 lanes, on |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| ordinary | default | kept | 425.4 | 158.1 | 54.5 | 37.6 |
| unpooled | default | removed | 215.0 | 179.7 | 89.2 | 47.5 |
| hybrid | runtime-async=on | kept | 325.2 | 86.6 | 63.0 | 24.5 |
| runtime | runtime-async=on | removed | 404.0 | 54.9 | 65.0 | 43.7 |

Numbers are medians of four process CPU measurements in µs per checked
response. On and off refer to socket inline completions. Keeping the
annotations says nothing about whether the runtime actually pools objects.

At 16 lanes the flag alone beat ordinary on CPU, throughput and p99 in
three of four pairs with inline completions and one of four without.
With inline completions the median rate rose from 35,055 to 57,354
responses/s and median p99 fell from 3.33 to 1.80 ms. Median peak RSS
rose from 40,120 to 41,762 KiB. Load generator CPU also fell from 28.2
to 19.2 µs per request. Without inline completions median p99 rose
from 3.79 to 5.19 ms. The combined change lost on p99 in all eight
16-lane pairs. This run does not reproduce the earlier general speedup.

The shared host was noisy. Even the ordinary build ranged from 27.7
to 46.6 µs per request at 16 lanes with inline completions. The one-lane
results include large swings in load generator cost. Four pairs cannot
isolate a scheduler effect or establish a performance ranking.

## What changes in the proof?

In the ordinary library the body of `RequestLine` runs in a generated
`MoveNext` method with 360 bytes of IL and 141 instructions. In the
hybrid build the declaration carries `MethodImplAttributes.Async` and
contains 108 bytes and 44 instructions, including two calls to
`AsyncHelpers.Await`. This is IL size, not generated machine code size.

[The inspector](../../../verification/inspect/Program.cs) follows the
interface mapping for conventional methods and reads the declaration
for runtime async. The new `--async-body` output nests the IL under
`body` and identifies the module and both method tokens. A normal proof
command rejects a runtime body with exit status 2 and empty stdout.
The old command crashed looking for a missing state machine.

The [first version of the inspector](https://github.com/davidfowl/wirelab/tree/f2d5b2a2/bench/csharp/runtime_async)
refused to use a runtime body in a proof, because the extractors only
knew awaiter calls and generated fields. They now read the new bodies
through [body.py](../../../verification/body.py). At an await they check
which task goes into the call and where its result is stored. That
suspension, exceptions and cancellation behave as documented at the call
is an assumption. [#288](https://github.com/davidfowl/wirelab/issues/288) tracks testing it.

[check.py](check.py) requires the shipped library's methods to be runtime
async and the proof input to match the diagnostic output.

With Lean 4.19.0 the [request line check](../../../evidence/check-request-line.py)
passed on the ordinary fixture and library. Changing the second delimiter
failed both Lean and the handler test. Changing only the suffix guard
failed Lean while the test still passed because version validation
masked the change. The caller check rejected a reversed empty-line branch.
These controls cover a specific path through the ordinary build.

## What happened on the wire?

The ordinary, unpooled and hybrid builds each passed 374 server schedules,
48 request body schedules and 3,486 handoff schedules. The combined
change passed the body and handoff schedules and 371 server schedules.
In `shutdown.olderFixed.expire` the [setup check](../../../conformance/shutdown.py#L301-L305)
could no longer separate the deadlines. The suite reported failure
after 21 of 24 shutdown passes and left both older-trailer schedules
untested. The same binaries passed all profiles on a second run.
The first run remains inconclusive about the server deadline.

## Reproduce

Linux x86-64, SDK 11.0.101, runtime 11.0.1, Go 1.27.5, four CPUs of
quota. The [64 samples](results.jsonl) record the library hash and
affinity per process. The [report](report.py) rejects incomplete rounds,
changed hashes, CPU overlap, inconsistent rates and invalid percentiles.
Replay from the repository root with Python 3.11 or later.

```sh
python -B -m unittest bench.csharp.runtime_async.test_report
python -B -m bench.csharp.runtime_async.report
python -B -m bench.csharp.runtime_async.report bench/csharp/runtime_async/repeat.jsonl
```

For fresh measurements use an empty working directory outside the
checkout. [build.py](build.py) starts from 5d74852f, the last revision
with generated state machines. Hashes can change across working directories.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
work=$(mktemp -d)
python -B -m bench.csharp.runtime_async.build "$work"
for arm in runtime hybrid ordinary unpooled; do
  (cd "$work/$arm" && python -B conformance/suite.py conformance/project.json --servers-only ".NET 11") \
    > "$work/$arm.suite" || echo "$arm requires review"
done
python -B -m bench.csharp.runtime_async.measure "$work" --repeat > "$work/results.jsonl"
python -B -m bench.csharp.runtime_async.report "$work/results.jsonl"
```

[The driver](measure.py) pins the example to CPUs 0 and 1 and the
Go client to 2 and 3 on this host. It rotates build order and reverses
condition order each round. Each fresh process serves 4,800 warmup and
9,600 measured GETs. The [Go loop](../../load.go) checks HTTP/1.1,
status, Date, the exact Hello World! body and the close decision on
reply 100. The first request includes dialing. A lane waits for its
response before offering another request. CPU clocks bracket the timed
work before latency sorting. Peak RSS covers the process lifetime through
the last response, including warmup. These trials do not measure allocation,
independent arrivals, slow peers or recovery after sustained pressure.
