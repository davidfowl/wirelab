[Socket scheduling](../DISPATCH.md) / [Issue #295](https://github.com/davidfowl/wirelab/issues/295)

# Can another connection finish while a callback is blocked?

**All 288 warmed requests completed within 500 ms.** The more surprising result came from a separate check. Linux initially reported zero watcher threads even as those threads were serving requests.

## How many workers were actually there?

In the [failed check](../../deployment/footprint/accepts/#a-failed-linux-check) at [9ffc5b26](https://github.com/davidfowl/wirelab/commit/9ffc5b26), the managed thread was named `HTTP watch`. Linux still showed the host name in `/proc/self/task/<tid>/comm`. The independent managed counter saw the threads. A zero count made the check for too many workers unreliable.

[7e51a28d](https://github.com/davidfowl/wirelab/commit/7e51a28d) moves the first name assignment to the [running thread](../../../src/csharp/SocketWatch.cs), before it starts waiting. Scheduling and limits are unchanged. The [check](../../../tests/library/csharp/WatchChecks.cs) counts exact names while handlers are blocked. On Linux it requires at least three watchers and at most the runtime processor count plus two.

| Socket path | Runtime processor count | Blocked handlers | Visible watchers |
| --- | ---: | ---: | ---: |
| Linux | 1 | 3 | 3 |
| Linux | 2 | 6 | 4 |
| Linux | 4 | 12 | 6 |
| Portable on Linux | 4 | 12 | 0 |

Reverting only the listener change reproduced zero. With four processors, [hiding the name](../../../evidence/check-csharp-watch.py) also gave zero, removing the worker cap gave 14 and preventing takeover timed out. Each change must now fail for its own reason. The count is a sample during the check. It cannot bound lifetime thread creation.

## What completed before release?

The [driver](../dispatch.py) warms all nine connections, then holds one handler or a producer after its first body byte. The clock starts just before sending to the other eight. Each reply must have the expected bytes and reach EOF before the shared deadline. The driver releases the callback separately and checks recovery.

| Socket dispatch | Async wait | Sync wait | Yield then sync wait |
| --- | ---: | ---: | ---: |
| Default | 32/32 | 32/32 | 32/32 |
| Inline | 32/32 | 32/32 | 32/32 |
| One inline socket thread | 32/32 | 32/32 | 32/32 |

Each cell combines both callback locations and two fresh processes per location. Trial two reversed the order. The [36 rows](dispatch.csv) retain CPU during the hold, sampled RSS and recovery time. The regular 2 s check also passed 64/64. A separate Native AOT run with the same listener change and the original checks passed 64/64 at 500 ms using the default and single inline settings. Only the JIT matrix is in the CSV.

The baseline also finished 64/64 at 500 ms. The change makes the worker count observable. These results cover warmed connections with one held callback. Admission, sustained pressure and CPU relative to nginx remain separate questions.

## Reproduce the JIT checks

Linux x64, kernel 6.18.64, .NET SDK 11.0.101, runtime 11.0.1. Run from the repository root with CPUs 0–3 available or select four available CPUs. Leave both socket overrides unset.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=4
dotnet build tests/library/csharp -c Release --disable-build-servers
binary=tests/library/csharp/bin/Release/net11.0/Checks.dll
for n in 4 2 1; do DOTNET_PROCESSOR_COUNT=$n dotnet "$binary" watch; done
dotnet "$binary" watch portable
taskset -c 0-3 python -B evidence/check-csharp-watch.py
taskset -c 0-3 python -B -m bench.csharp.dispatch --check --window-ms 2000
work=$(mktemp -d)
taskset -c 0-3 python -B -m bench.csharp.dispatch --trials 2 --window-ms 500 > "$work/dispatch.csv"
python -B -m bench.csharp.dispatch --report "$work/dispatch.csv"
python -B -m bench.csharp.dispatch --report bench/csharp/watch_count/dispatch.csv
python -B tla/check-socket-watch.py
```

The [TLA+ model](../../../tla/SocketWatch.tla) explored 44,109 distinct states for three connections and two sends with fairness assumptions. Losing a report or arming blindly violated an invariant. Keeping the batch or disabling takeover broke temporal properties. The model permits a stuck handler and abstracts away native names, thread counts and elapsed time. There is no refinement proof from this C# code to the model.
