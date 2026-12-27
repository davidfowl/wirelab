# Does the C17 listener stop the way the scenario says?

[shutdown.vigil](../../../../vigil/models/shutdown.vigil) states what each client is owed when a server stops. This directory records the scenario's marks from the [C17 listener](../../../../src/c) and gives them to `vigil judge`.

| Client | Asks at | Needs | Owed |
| --- | --- | --- | --- |
| 1 | 100 ms | 600 ms | Its reply. Stop comes at 300 ms and the grace period is 1,000 ms. |
| 2 | 200 ms | 3,000 ms | To be told. It cannot finish by 1,300 ms. |
| 3 | 500 ms | 50 ms | To be told. It came after stop. |

[host.c](host.c) uses the listener's public API only. Its handler holds a request for the time in the path and checks `wl_cancelled`. It writes `started`, `cut`, `stop_began` and `stopped` with the time on `CLOCK_MONOTONIC`. [run.py](run.py) is the three clients. It writes `asked`, then `answered` for a 200 or `told` for any other reply, a closed connection or a refused one. Each run is followed by a control whose handler ignores cancellation.

```sh
src/c/build.sh core
python3 tests/server/shutdown/vigil/run.py vigil/traces/shutdown_c17.trace 5
vigil/bin/vigil judge vigil/models/shutdown.vigil vigil/traces/shutdown_c17.trace --unit ns
```

## What the recorded runs show

[The trace](../../../../vigil/traces/shutdown_c17.trace) was recorded at 6e82a979 with cc 13.3.0 on Linux 6.18, x86-64.

| | Five stops | Five controls |
| --- | --- | --- |
| Client 1 answered with 200 | 5 | 5 |
| Client 2 cut at grace expiry and told | 5 | 0: told when its handler returned, 2,900 ms after stop |
| Client 3 told | 5 | 5 |
| Stop to `wl_serve` returning | 1,050.0 to 1,050.7 ms | 2,900.9 to 2,901.4 ms |
| Verdict | Every judged property holds | Violates `gone_in_time` |

The listener returned 50 ms after its 1,000 ms grace period in every stop. The scenario allows the grace period plus an allowance, set here to the 1,000 ms of [SHUTDOWN.md](../../../../spec/SHUTDOWN.md#how-can-a-timed-out-writer-miss-the-stop-budget). With no allowance these runs would fail. Where the 50 ms goes was not investigated.

## What this does not show

- `workers_return` reads the model's pool. `judge` lists it as not judged. That `wl_serve` returned says workers were joined; it is not this property.
- "Nothing new starts after stop" is an assertion inside the model. Here client 3 was refused before any handler ran, in ten runs of one schedule.
- One machine, one compiler, loopback, five runs. C#, Blood and Rattle were not run.
