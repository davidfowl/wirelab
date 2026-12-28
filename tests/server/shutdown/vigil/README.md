# Do our servers stop the way the scenario says?

[shutdown.vigil](../../../../vigil/models/shutdown.vigil) states what each client is owed when a server stops. This directory records the scenario's marks from the [C17](../../../../src/c), [Blood](../../../../src/blood), [C#](../../../../src/csharp) and [Rattle](../../../../src/rattle) servers and gives them to `vigil judge`.

| Client | Asks at | Needs | Owed |
| --- | --- | --- | --- |
| 1 | 100 ms | 600 ms | Its reply. Stop comes at 300 ms and the grace period is 1,000 ms. |
| 2 | 200 ms | 3,000 ms | To be told. It cannot finish by 1,300 ms. |
| 3 | 500 ms | 50 ms | To be told. It came after stop. |

Each host uses its library's public API only. Its handler holds a request for the time in the path and gives up when the library says grace has expired. It writes `started`, `cut`, `stop_began` and `stopped` with the time on `CLOCK_MONOTONIC`. [run.py](run.py) is the three clients. It writes `asked`, then `answered` for a 200 or `told` for any other reply, a closed connection or a refused one. Each run is followed by a control whose handler does not cooperate.

| Server | Host | How the handler learns of expiry | The control |
| --- | --- | --- | --- |
| C17 | [host.c](host.c) | Polls `wl_cancelled` every millisecond | Does not poll |
| Blood | [host.blood](blood/host.blood) | Its wait is ended by the library | Spins on a flag |
| C# | [Program.cs](csharp/Program.cs) | Its cancellation token | Blocks its thread with `Thread.Sleep` |
| Rattle | [shutdown_marks.rs](../../../../src/rattle/checks/shutdown_marks.rs) | Polls `is_cancelled` every millisecond | Sleeps through it |

A Blood handler holds neither the clock nor standard output. A watcher task stamps its marks, up to 200 microseconds late.

```sh
src/c/build.sh core
(cd src/rattle && bazel build :shutdown_marks)
python3 tests/server/shutdown/vigil/run.py vigil/traces/shutdown_c17.trace c17 5
python3 tests/server/shutdown/vigil/run.py vigil/traces/shutdown_blood.trace blood 5
python3 tests/server/shutdown/vigil/run.py vigil/traces/shutdown_csharp.trace csharp 5
python3 tests/server/shutdown/vigil/run.py vigil/traces/shutdown_rattle.trace rattle 5
for s in c17 blood csharp rattle; do vigil/bin/vigil judge vigil/models/shutdown.vigil vigil/traces/shutdown_$s.trace --unit ns; done
```

## What the recorded runs show

Five stops and five controls of each, on one machine: Linux 6.18, x86-64, cc 13.3.0, Blood 0.0.19, .NET SDK 11.0.101. C17 was recorded at 6e82a979, Blood and C# at 8876d15f, Rattle at a46a0b3c. Rattle is the native Bazel build with its contracts, and [run.py](run.py) refuses a binary that differs from its verdict.

| In five stops | C17 | Blood | C# | Rattle |
| --- | --- | --- | --- | --- |
| Client 1 answered with 200 | 5 | 5 | 5 | 5 |
| Client 2 cut at grace expiry and told | 5 | 5 | 5 | 5 |
| Client 3 told, and how soon | 5, within 1.0 ms | 5, within 0.7 ms | 5, within 0.8 ms | 5, within 0.9 ms |
| A handler started for client 3 | 0 | 0 | 0 | 0 |
| Stop to the listener returning | 1,050.0 to 1,050.7 ms | 1,000.7 to 1,001.0 ms | 1,002.8 to 1,008.1 ms | 1,000.6 to 1,001.4 ms |
| Verdict | Every judged property holds | Every judged property holds | Every judged property holds | Every judged property holds |

| In five controls | C17 | Blood | C# | Rattle |
| --- | --- | --- | --- | --- |
| Stop to the listener returning | 2,900.9 to 2,901.4 ms | 2,900.9 to 2,901.2 ms | 2,903.8 to 2,905.5 ms | 2,901.0 to 2,901.3 ms |
| Verdict | Violates `gone_in_time` | Violates `gone_in_time` | Violates `gone_in_time` | Violates `gone_in_time` |

The scenario allows the grace period plus an allowance, set here to the 1,000 ms of [SHUTDOWN.md](../../../../spec/SHUTDOWN.md#how-can-a-timed-out-writer-miss-the-stop-budget). The C17 listener returned 50 ms after its grace period in every stop, and Blood, C# and Rattle within 8.1 ms. Where C17's 50 ms goes was not investigated.

## What a handler has to do to hold a listener

The first controls for Blood and C# did not fail. A Blood handler waiting on a flag has its wait ended when grace expires. A C# handler awaiting a delay that ignores its token is abandoned, and the listener returns on time. Only a handler that keeps its thread holds either listener past the budget: a spin in Blood, a blocking sleep in C#. A Rattle handler always has a thread, so it holds the listener unless it looks at the handle. [SHUTDOWN.md](../../../../spec/SHUTDOWN.md#where-the-rfc-ends) says the same of C#: a synchronous callback can prevent exit.

The first C# host opened the listening socket itself and lent it to the library. Client 3 was then not told until the host closed the socket, 800 ms later. With the library opening its own listener, client 3 is refused within a millisecond. The recorded runs use the second.

## What this does not show

- `workers_return` reads the model's pool. `judge` lists it as not judged. That a listener returned says its workers were joined; it is not this property.
- "Nothing new starts after stop" is an assertion inside the model. Here no handler started for client 3 in forty runs of one schedule.
- One machine, loopback, five runs each.
