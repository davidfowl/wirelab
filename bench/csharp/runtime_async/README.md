# Does .NET 11 runtime async help this server?

**Keep compiler-generated state machines.** At 16 connections the
compiler flag alone reduced median server CPU from 37.6 to 24.5 µs per
GET with inline completions, but raised it from 54.5 to 63.0 µs without
them. The runtime still needs production support and a way to verify
the code executed across each await.

[Microsoft describes the feature as preview](https://github.com/dotnet/docs/blob/25862682b8bbf636580ab70f6b28eb39bac8b08a/docs/csharp/asynchronous-programming/runtime-async.md#L19-L34).
The SDK can build a library targeting net11.0 with this feature even
when the project does not opt into preview APIs. That distinction matters
when deciding whether to ship.

## Separate the two changes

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

Why refuse a readable body? The [writer](../../../verification/writer_path.py)
and [dispatch](../../../verification/dispatch_path.py) checks recognize
awaiter calls and generated fields. A proof for runtime async must
account for suspension, resumption, exception delivery and cancellation
at the new calls. Merely decoding their operands establishes none of that.

[The matrix](check.py) inspected 11 public library methods and 17 direct
fixture methods in each of four builds. All 56 conventional proof inputs
matched the previous inspector byte for byte. All 56 runtime bodies
were readable in diagnostic mode and rejected in proof mode. A second
agent independently rebuilt the inspector and both library layouts
from e34cedf0 and reproduced the distinction on all 11 library methods.
The reviewer replayed the archive and controls without rerunning live traffic.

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

The full verification suite, client profiles and client benchmarks were
not rerun. Reconsider the compiler setting when production support is
documented, the new proof paths reject the same deliberate changes,
and both endpoints have repeated measurements under controlled load.

## Reproduce

Linux x86-64, SDK 11.0.101, runtime 11.0.1, Go 1.27.5, four CPUs of
quota. The [64 samples](results.jsonl) record the library hash and
affinity per process. The [report](report.py) rejects incomplete rounds,
changed hashes, CPU overlap, inconsistent rates and invalid percentiles.
Replay from the repository root with Python 3.11 or later.

```sh
python -B -m unittest bench.csharp.runtime_async.test_report
python -B -m bench.csharp.runtime_async.report
```

For fresh measurements use an empty working directory outside the
checkout. Compare the inspector against the earlier revision on the
same assemblies. Hashes can change across working directories.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
work=$(mktemp -d)
mkdir "$work/base"
git archive 80c1d4a6 global.json verification/inspect | tar -x -C "$work/base"
dotnet build "$work/base/verification/inspect" -c Release
dotnet build verification/inspect -c Release
python -B -m bench.csharp.runtime_async.build "$work"
python -B -m bench.csharp.runtime_async.check "$work" \
  --baseline "$work/base/verification/inspect/bin/Release/net11.0/Inspect.dll"
for arm in runtime hybrid ordinary unpooled; do
  (cd "$work/$arm" && python -B conformance/suite.py conformance/project.json --servers-only ".NET 11") \
    > "$work/$arm.suite" || echo "$arm requires review"
done
python -B -m bench.csharp.runtime_async.measure "$work" > "$work/results.jsonl"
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
