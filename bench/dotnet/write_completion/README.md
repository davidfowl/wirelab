# Does a synchronous write shortcut pay for itself?

**Keep the pooled async writer.** [#209](https://github.com/davidfowl/wirelab/issues/209)
observed 3,840 small replies without a suspended deadline write. In
[#211](https://github.com/davidfowl/wirelab/issues/211) the shortcut saved
zero managed bytes in all four in-memory workloads. Small-reply server
CPU on loopback changed by less than 0.5% in either direction. An
identical-build control tripped the original investigation threshold.
This run cannot establish a speedup. [#5](https://github.com/davidfowl/wirelab/issues/5)
stays open.

## What must a successful write do?

The [library](../../../src/csharp/HttpResponseBody.cs) checks the deadline,
awaits the stream once and checks again after success. The temporary
[candidate](Candidate.cs.in) uses a stack struct and builder.Start to
isolate the caller's execution context. It calls GetResult directly on
immediate success. Other returned operations go through a pooled async
helper. A direct exception becomes a failed operation the caller can await.
This still starts a state machine. Only the successful synchronous path
avoids the compiler-generated await and its builder completion.

The [direct checks](Contract.cs.in) give a test assembly access to the
internal helper in disposable builds only. A fake clock tests ticks 99,
100 and 101 against a 100-tick limit. The stream checks bytes and token.
A source counts result consumption for immediate and delayed writes,
including a completion between status sampling and continuation setup.
Cancellation while pending must leave the operation outstanding until
the stream releases it. A transport failure retains its identity even
when the deadline or cancellation would otherwise stop the write.

The [public check](Check.cs.in) runs four two-request pipelines per build.
It swaps the order of 3-byte and 65,536-byte replies and gates each write
or completes it immediately. It checks the two handlers, ambient values,
write order, response fields and bytes through the last byte of the body.

| Deliberate change | Observation required by the test |
| --- | --- |
| Return ValueTask.FromException for cancellation | Leading check produces a faulted operation instead of a canceled one |
| Forward a pending write's cancellation through SetException | The exception matches but the completed operation reports a fault |
| Skip GetResult on immediate success | Source records no consumption |
| Omit the second fast-path check | Completion at the limit escapes cancellation |
| Call MoveNext directly | Stream changes caller context and the separate body inherits the head write's value |

Reviewer `replay151` reproduced the contract, saved report, Python tests
and Lean checks at 7177792 in another checkout. The first alteration
above passed that revision. Awaiting the operation still threw the same
exception. All three leading cancellations changed status in the altered
build. The next check at d917c59 sampled status for all three leading
cases and writes already complete at the sample.

### What if the operation was still pending?

We handed the second altered build to the d917c59 test. **It passed.**
The test sampled the operation while pending, then awaited it. Both
versions threw the same exception. After consumption the pool could
already have reused the backing object, so inspecting status then would
be too late. The old result depends on the schedule.

The new test registers a completion signal before releasing a held
write. Once signaled, it checks `IsCanceled` and `IsFaulted`, then calls
`GetResult` exactly once. The same altered build failed with
`Wrong completed operation status`. Both original variants passed,
including a stream that throws directly with a different cancellation
token. All five deliberate changes were caught.

Reviewer `batch_review` independently reproduced the saved report,
the four Python tests and the paired thresholds at d917c59. The
contract and public checks were rebuilt during integration. Neither
timed library nor the benchmark driver changed. We did not repeat
the live timing measurements.

[Lean](Completion.lean) checks both abstract algorithms against an event
sequence, one consumption per returned operation, transport failure
priority and a counterexample to checking just the result. The pending
flag models actual suspension. The proof assumes a lawful awaiter,
eventual completion and context restoration by Start. It abstracts both
stop reasons to a single result. The status model keeps cancellation
separate from a fault. `missedCancellation` shows why an early sample
can miss the difference. `signaled` assumes the signal follows completion
and proves a subsequent sample exposes any mismatch before consumption.
Mapping the C# branches to these events
is manual. Runtime scheduling, IL and buffer lifetime remain outside the
proof.

## What changed under load?

Base d17bc96808cd277c7ecff9c215d3edd50d81cb69, Linux x64, .NET SDK
11.0.101, two logical processors advertised to .NET. Concurrent compiler
work shared the host. The [shared driver](../absolute/run.py) runs eight
alternating process pairs with tiering disabled for CPU samples, 4,096
warmup and 16,384 measured operations per workload per process. Four
BenchmarkDotNet launches in stock/candidate/candidate/stock order use
three warmups and five measured iterations targeting 150 ms. The shared
report labels the candidate span.

| Workload | B/op in all launches | Median paired CPU | Elapsed | Both higher |
| --- | ---: | ---: | ---: | ---: |
| links | 672 | −16.9% | −16.9% | 2/8 |
| many | 6,288 | +10.7% | +12.3% | 6/8 |
| wide | 8,920 | −5.3% | −5.1% | 3/8 |
| split | 672 | −20.6% | −20.7% | 3/8 |

The [loopback driver](../../paired/run.py) used 128 fresh server
processes, each with 2,048 warmup and 4,096 measured GETs. AA runs
stock against itself. AB substitutes only the library. CPU measures
server work. Wall time includes client scheduling. The replay also gives
per-arm throughput, process peak memory, p50, p99 and allocation changes.
Deltas are medians of within-pair changes.

| Run | Lanes | Body B | CPU | Wall | p99 | Both CPU and wall higher | p99 higher |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| AA | 1 | 3 | +3.10% | +3.83% | −6.34% | 3/8 | 3/8 |
| AA | 1 | 65536 | +24.53% | +24.09% | +38.45% | **7/8** | 5/8 |
| AA | 4 | 3 | −10.99% | +4.51% | +41.67% | 2/8 | 6/8 |
| AA | 4 | 65536 | −13.44% | −19.38% | −47.72% | 0/8 | 2/8 |
| AB | 1 | 3 | −0.48% | −18.21% | −30.85% | 3/8 | 3/8 |
| AB | 1 | 65536 | +8.01% | +11.87% | +4.53% | 6/8 | 4/8 |
| AB | 4 | 3 | +0.26% | −6.98% | −48.95% | 4/8 | 3/8 |
| AB | 4 | 65536 | −5.99% | +0.62% | −13.96% | 3/8 | 4/8 |

The [#198 criteria](../header_capacity/single/sockets.py) flag median
CPU and wall increases both strictly above 5% with both higher in at
least seven pairs, or median p99 above +5% with at least seven increases.
Only the one-lane large-body AA run flagged. Repeat on an idle machine
before attributing timing differences to this change.

## Replay the writer experiment from the repository root

Use Lean 4.19.0 and the pinned SDK. Keep assertions enabled. Run the
capture with exclusive access to the loopback ports if namespace
creation is unavailable, as on this host. Use fresh output paths.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
d=bench/dotnet/write_completion
m=bench.dotnet.write_completion
lean "$d/Completion.lean"
python -B -m unittest "$m.test_run"
python -B -m "$m.run" --report "$d/results"
ulimit -c 0
python -B -m "$m.run" --check
python -B -m "$m.run" --capture ../completion-raw
python -B -m "$m.compact" ../completion-raw ../completion-results
```

[Export](compact.py) keeps the driver and library hashes, workload
measurements, process samples and paired CSV counters. It checks that
the shared replay prints the same summary before and after projection.
Inspect the selected fields before sharing. The raw reports include
machine details and stay outside the repository.
