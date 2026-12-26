# How many deliberate faults do the C# tests miss?

`python evidence/mutate.py FILE` changes one small thing in a C# source file, builds, and runs the tests. It repeats for every fault it can make: a flipped comparison, `&&` for `||`, a number raised by one, `true` for `false`, a removed call, a removed `throw`. A fault that no test notices is a missing test, or code that does nothing.

This is [#89](https://github.com/davidfowl/wirelab/issues/89). **It is not finished.** The numbers below use only the checks that need no socket. The suites that start servers have seen only a few of the survivors.

## First stage: checks with no socket

Fifteen checks, including the [simulation](../tests/library/csharp/SimulationChecks.cs) and both [seeded schedules](../tests/library/csharp/ScheduleChecks.cs). Run on 25 December 2026.

| File | Faults | Did not compile | Caught | Survived | Rows |
|---|---:|---:|---:|---:|---|
| `src/csharp/Server.cs` | 321 | 15 | 138 | 168 | [server-socket-free.csv](mutation/server-socket-free.csv) |
| `src/csharp/HttpRequestBody.cs` | 19 | 5 | 9 | 5 | [request-body-socket-free.csv](mutation/request-body-socket-free.csv) |
| `src/csharp/Application.cs` | 228 | 17 | 97 | 114 | [application-socket-free.csv](mutation/application-socket-free.csv) |

What caught the 138 in `Server.cs`: the simulation 64, the chunk line check 23, the handoff lifetime check 10, the request line check 9, the buffered schedule 8, and others 24. In `HttpRequestBody.cs` the streaming schedule caught 7 of the 9. In `Application.cs`, which writes responses, the buffered schedule caught 29 of the 97, the asynchronous response check 18, and the simulation, the read publication check and the response writer check 10 each. That run used sixteen checks, with the streaming schedule added.

The 168 survivors are **not** 168 missing tests. This stage never starts a listener, so all 21 faults in the listener code survive it. It never runs the client paths that share this file, and it does not include the conformance gate. By area: listener 21 of 22 survive, parser helpers 39 of 93, body reads 18 of 44, the request line 12 of 23, the request loop 78 of 139.

## Second stage: suites that start servers

`--again REPORT --sockets` retries the survivors with the framing test, the consumer, teardown and idle tests, the .NET 11 server gate and the deadline test. It takes about a minute per fault and needs the fixed ports to itself.

It was stopped after the first 25 or so survivors, to free the ports for other work. In that stretch the server gate and the teardown test caught most of the listener faults. Eleven survived both stages:

| Line | Fault | Reading |
|---|---|---|
| `idle.Take(slot, accepted);` | removed | **Missing test in the gate.** The idle watcher never learns of the connection. The idle slot test catches this, and the tool's socket list now includes it. |
| `socket.NoDelay = true;` | `false` | **No test.** A performance setting. |
| `if (k < 1) throw` in the field parser | `k <= 1`, `k < 2` | **Missing test.** A field name of one letter would be refused and nothing notices. |
| The hex digit bounds in `Count` | three faults | Probably dead code. Chunk sizes moved to another parser, and lengths are decimal. To confirm. |
| `stop.ThrowIfCancellationRequested();` | removed | Repeats a check made just before it. |
| `socket.Blocking = true`, the start of the discard window, clearing the rented buffer | three faults | No visible difference, or a hygiene setting no test can see. |

## What this run taught us

- With equal time limits, a server with no handler timer passed every schedule, because the body timer was still running and cut the handler off at the same moment. The schedules now use four different limits and require each cut at its own.
- A fault can survive because the test is missing, because the code is unreachable, or because two different programs behave the same. Only the first is a gap. Sorting the survivors is the remaining work.

## Not done

- The second stage over all 168 survivors, and over the other C# files.
- Blood and Rattle. Their builds are slower, so this needs a smaller set of faults.
- Sorting survivors into missing test, dead code and no difference.
