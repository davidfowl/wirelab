# Do our servers stop the way the scenario says?

[shutdown.vigil](../../../../vigil/models/shutdown.vigil) states what each client is owed when a server stops. This directory records the scenario's marks from the [C17](../../../../src/c), [Blood](../../../../src/blood), [C#](../../../../src/csharp) and [Rattle](../../../../src/rattle) servers and gives them to `vigil judge`.

| Client | Asks at | Needs | Owed |
| --- | --- | --- | --- |
| 1 | 100 ms | 600 ms | Its reply. Stop comes at 300 ms and the grace period is 1,000 ms. |
| 2 | 200 ms | 3,000 ms | To be told. It cannot finish by 1,300 ms. |
| 3 | 500 ms | 50 ms | To be told. It came after stop. |

Each host uses its library's public API only. Its handler holds a request for the time in the path and gives up when the library says grace has expired. It writes `started`, `cut` (Blood records `watch_cut`), `stop_began` and `stopped` with the time on `CLOCK_MONOTONIC`. [run.py](run.py) is the three clients. It writes `asked`, then `answered` for a 200 or `told` for any other reply, a closed connection or a refused one. Each run is followed by a control whose handler does not cooperate.

| Server | Host | How the handler learns of expiry | The control |
| --- | --- | --- | --- |
| C17 | [host.c](host.c) | Polls `wl_cancelled` every millisecond | Does not poll |
| Blood | [host.blood](blood/host.blood) | Its wait is ended by the library | Spins on a flag |
| C# | [Program.cs](csharp/Program.cs) | Its cancellation token | Blocks its thread with `Thread.Sleep` |
| Rattle | [shutdown_marks.rs](../../../../src/rattle/checks/shutdown_marks.rs) | Polls `is_cancelled` every millisecond | Sleeps through it |

Select the [shutdown policy](../../../../spec/SHUTDOWN.md#may-a-handler-outlive-its-connection)
from the host API before the trial. The driver writes the scenario and
observed marks into every trace. C17 uses scenario 2, Rattle uses 3,
C# uses 4 and Blood uses 5. All four have the same requests and deadlines.

`cut` is the handler noticing expiry. In Blood a watcher records
`watch_cut` when it sees expiry. Its 200 µs polling interval gives no
upper bound on scheduling delay. In a fresh trial the peer saw EOF
before the watcher noticed. The handler can wake through scope
cancellation first. New trials require the handler to signal its own
notice by listener return and the control to withhold that signal.
The driver fails if the host exits unsuccessfully.

The five archived Blood stops predate that check. Their watcher mark
was renamed from `cut` to `watch_cut`. All recorded times and event
orders are unchanged. None of the four hosts stamps callback return.

```sh
(cd src/rattle && bazel build :shutdown_marks)
python3 tests/server/shutdown/vigil/run.py spec/vigil/traces/shutdown_c17.trace c17 5
python3 tests/server/shutdown/vigil/run.py spec/vigil/traces/shutdown_blood.trace blood 5
python3 tests/server/shutdown/vigil/run.py spec/vigil/traces/shutdown_csharp.trace csharp 5
python3 tests/server/shutdown/vigil/run.py spec/vigil/traces/shutdown_rattle.trace rattle 5
for s in c17 blood csharp rattle; do vigil/bin/vigil judge vigil/models/shutdown.vigil spec/vigil/traces/shutdown_$s.trace --unit ns; done
```

## What the recorded runs show

Five stops and five controls of each, on one machine: Linux 6.18, x86-64, cc 13.3.0, Blood 0.0.19, .NET SDK 11.0.101. C17 was recorded at 6e82a979, Blood and C# at 8876d15f, Rattle at a46a0b3c. Rattle is the native Bazel build with its contracts, and [run.py](run.py) refuses a binary that differs from its verdict.

| In five stops | C17 | Blood | C# | Rattle |
| --- | --- | --- | --- | --- |
| Client 1 answered with 200 | 5 | 5 | 5 | 5 |
| Client 2 told and expiry observed | 5 | 5 | 5 | 5 |
| Client 3 told, and how soon | 5, within 1.0 ms | 5, within 0.7 ms | 5, within 0.8 ms | 5, within 0.9 ms |
| A handler started for client 3 | 0 | 0 | 0 | 0 |
| Stop to the listener returning | 1,050.0 to 1,050.7 ms | 1,000.7 to 1,001.0 ms | 1,002.8 to 1,008.1 ms | 1,000.6 to 1,001.4 ms |
| Verdict | Every judged property holds | Every judged property holds | Every judged property holds | Every judged property holds |

| In five controls | C17 | Blood | C# | Rattle |
| --- | --- | --- | --- | --- |
| Stop to the listener returning | 2,900.9 to 2,901.4 ms | 2,900.9 to 2,901.2 ms | 2,903.8 to 2,905.5 ms | 2,901.0 to 2,901.3 ms |
| Verdict | Violates `gone_in_time` and `conformance` | Violates `gone_in_time` and `conformance` | Violates `gone_in_time` and `conformance` | Violates `gone_in_time` and `conformance` |

The scenario allows the grace period plus an allowance, set here to the 1,000 ms of [SHUTDOWN.md](../../../../spec/SHUTDOWN.md#how-can-a-timed-out-writer-miss-the-stop-budget). The C17 listener returned 50 ms after its grace period in every stop, and Blood, C# and Rattle within 8.1 ms. Where C17's 50 ms goes was not investigated.

## What a handler has to do to hold a listener

The first controls for Blood and C# did not fail. A Blood handler waiting on a flag has its wait ended when grace expires. A C# handler awaiting a delay that ignores its token is abandoned, and the listener returns on time. Only a handler that keeps its thread holds either listener past the budget: a spin in Blood, a blocking sleep in C#. A Rattle handler always has a thread, so it holds the listener unless it looks at the handle. [SHUTDOWN.md](../../../../spec/SHUTDOWN.md#where-the-rfc-ends) says the same of C#: a synchronous callback can prevent exit.

The first C# host opened the listening socket itself and lent it to the library. Client 3 was then not told until the host closed the socket, 800 ms later. With the library opening its own listener, client 3 is refused within a millisecond. The recorded runs use the second.

## What if a request and the stop collide?

In the runs above the requests are far from the stop. [race.py](race.py) sends sixty around it, from 12 ms before to 4 ms after, and half of them on connections that are already open. Who wins differs from run to run. [stop_race.vigil](../../../../spec/vigil/stop_race.vigil) says what may not: a request whose handler started is answered with 200, every other client is told, and nothing starts after the listener has returned.

```sh
python3 tests/server/shutdown/vigil/race.py ../scratch/race.trace csharp 40
vigil/bin/vigil judge spec/vigil/stop_race.vigil ../scratch/race.trace --unit ns
```

| In 40 stops on 29 December 2026 | C17 | Blood | C# | Rattle |
| --- | --- | --- | --- | --- |
| Requests answered | 1,791 | 1,674 | 1,889 | 1,791 |
| Clients told | 609 | 726 | 511 | 609 |
| Slowest stop | 54 ms | 7 ms | 11 ms | 10 ms |
| Broken rules | 0 | 0 | 0 | 0 |

The first two rows depend on when the clients got to run. Do not compare the servers by them. Five stops of each are [kept](../../../../spec/vigil/traces), and `verify.sh` runs ten.

**Does it notice a mistake?** We changed copies of two servers so that the stop also ends the grace period. Then started requests were cut off in 5 of 5 stops of C# and 2 of 5 of Blood. That is a matter of luck, so run ten or more. We did not break C17 or Rattle.

**Two mistakes of ours came first.** The Blood host answered 404 to every client but three, and then nothing can go wrong. The driver now refuses a race that one side wins too often. The same host also stamped `started` with a time from before it looked, so a handler seemed to start before its request.

## What if the grace period runs out just then?

`race.py --cut` looks at the other end of the stop. Sixty requests are in hand when it comes: thirty handlers at work and thirty uploads that still miss their last bytes. The grace period is 150 ms, and every one of them ends between 8 ms before its end and 16 ms after. An upload also sends a byte during the stop. [stop_cut.vigil](../../../../spec/vigil/stop_cut.vigil) says what each is owed:

- Nobody is cut off before the whole period has passed, counted from the order to stop.
- After it, everybody hears: a reply, a 503 or a closed connection.
- The listener returns within the period plus the [scheduling allowance](../../../../spec/SHUTDOWN.md).

| In 40 stops on 29 December 2026 | C17 | Blood | C# | Rattle |
| --- | --- | --- | --- | --- |
| Handlers answered, told | 441, 759 | 418, 782 | 750, 450 | 431, 769 |
| Uploads answered, told | 430, 770 | 382, 818 | 758, 442 | 402, 798 |
| First client cut off after | 150.06 ms | 150.19 ms | 152.43 ms | 150.06 ms |
| Slowest stop | 209 ms | 154 ms | 164 ms | 162 ms |
| Broken rules | 0 | 0 | 0 | 0 |

**It found a mistake in C17.** Its clock counts whole milliseconds and drops the rest, so the period ended up to a millisecond early. Three of the first five stops cut somebody off too soon, by 0.6 ms at most. The period now starts at the next whole millisecond. The other three servers were right.

C# answers more requests because its timer goes off a few milliseconds late. C17 is the slowest to return because it looks at the clock every 50 ms.

**Does it notice a mistake?** A copy of Blood that ends an upload when it sends its next byte during a stop failed 10 of 10 stops. Before our uploads sent that byte, the same copy passed all ten. A copy of C# whose period is 8 ms short failed 4 of 10. We did not break Rattle.

Neither race covers replies longer than a few bytes.

## What this does not show

- `workers_return` and `joined` are checked on the matching model runs. The recorder cannot see either directly.
- "Nothing new starts after stop" is an assertion inside the model. Here no handler started for client 3 in forty runs of one schedule.
- One machine, loopback, five runs each.
