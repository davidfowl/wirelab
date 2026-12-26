[Connection policy](../../../../spec/CONNECTIONS.md) / [#152](https://github.com/davidfowl/wirelab/issues/152)

# Can the watcher reach a silent socket after 32 readable ones?

The listener is full. A new TCP client is waiting in its accept queue. Every slot entered its idle wait at the same instant. Each of the first peers has one `G` in the kernel receive buffer. The test holds their workers just before the receive call. The last peer is silent, with a real receive pending on its idle token.

| Readable peers | Total slots | First poll cancelling the silent receive at 8ef1c4a | With continuation |
| ---: | ---: | ---: | ---: |
| 31 | 32 | 1 | 1 |
| 32 | 33 | Still pending after 10 | 2 |
| 127 | 128 | Earlier assertion stopped the run | 4 |

The test links [IdleSlots.cs](../../../../src/csharp/IdleSlots.cs) directly. [ManualClock](../../../library/csharp/ManualClock.cs) advances 100 ms per poll. The listener, queue, socket availability and receive cancellation use real loopback TCP. Poll counts measure selection in this schedule, not elapsed service latency.

On every poll the test requires all queued bytes and their idle tokens to survive. It waits for the last receive to report cancellation with its own token, then acts as the worker, ends input and releases that slot. It accepts the waiting client into the same slot, exchanges one byte in each direction and reads every preserved `G`. The [public listener simulation](../../simulation/ListenerSchedules.cs) separately exercises the server workers and HTTP responses.

## Run on .NET 11

From the repository root run the following. The listener binds an ephemeral IPv4 loopback port. If the host denies network namespace creation, run the last command without `python tools/netns.py`.

```sh
source env.sh
testdir=tests/server/admission/idle_sweep
dotnet build "$testdir" -c Release
python tools/netns.py dotnet "$testdir/bin/Release/net11.0/IdleSweep.dll"
```

To repeat the original failure with the same harness, put the old source and outputs in a separate temporary directory. Expect exit code 1 and `Silent slot behind 32 readable peers still waiting after 10 polls` following the successful 31-peer check.

```sh
work=$(mktemp -d)
git show 8ef1c4a:src/csharp/IdleSlots.cs > "$work/IdleSlots.cs"
dotnet build "$testdir" -c Release --artifacts-path "$work/old" \
  -p:IdleSlotsSource="$work/IdleSlots.cs"
python tools/netns.py dotnet "$work/old/bin/IdleSweep/release/IdleSweep.dll"
```

## What happened under load?

[Measurements on b7f1c2e](progress.json) use 128 incumbent clients, each making an initial GET and 40 follow-ups. Each complete run should yield 5,248 incumbent replies. The waiter is separate. The client requests a 30 ms pause between follow-ups. A split GET sends its first byte before that pause. The ordinary example uses the process meter. A separate disposable build logs worker events. Neither build shares event timestamps with the other.

| Build and write schedule | Verified | Failed | Never attempted | Waiter reply (ms) | Client pause p99 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ordinary, whole GET | 5,224 | 1 | 23 | 849.644 | 239.200 |
| Ordinary, split GET | 5,248 | 0 | 0 | 1,401.716 | 251.382 |
| Worker events, whole GET | 5,198 | 2 | 48 | 665.778 | 210.408 |
| Worker events, split GET | 5,248 | 0 | 0 | 1,118.339 | 161.435 |

The ordinary whole-GET run used 2.792 s of process CPU, allocated 6,286,664 managed bytes and sampled 47,398,912 resident bytes. Its slowest thread-pool probe took 92.005 ms. No named workers were measurable, so individual worker wait time is unknown. The client that lost its reply tried the next send 243.436 ms after verifying the previous response. The ordinary run cannot locate retirement within that interval.

In the two observed failures the clients attempted their next sends 39.772 and 48.320 ms after verifying their replies. The server had already been waiting for 105.888 and 115.695 ms respectively **before** that verification. Each retirement decision preceded the next send attempt. Neither trace establishes when those bytes entered the receive queue. The instrumented whole-GET run skipped only two readable peers in total, so it never exhausted a 32-peer page. These failures remain under [#4](https://github.com/davidfowl/wirelab/issues/4).

The [saved summaries](progress.json) include the three misses, both matched worker histories and hashes of the original captures. They omit the other per-request samples. Replay the two Lean interval bounds from the repository root with the following command. It checks arithmetic on recorded events. It cannot authenticate those events or reconstruct the ordinary worker timeline.

```sh
source env.sh
python - <<'PY'
import json
from pathlib import Path
from tests.server.admission.busy_gap.report import prove, split_wait
data = json.loads(Path("tests/server/admission/idle_sweep/progress.json").read_text())
misses = data["workloads"]["observed"]["misses"]
for miss in misses:
    assert all(miss[k] == v for k, v in split_wait(miss["worker"]).items())
assert prove([m["worker"] for m in misses]) == 2
PY
```

For a new load run, build `examples/csharp` in Release mode. Use a fresh output directory and preserve it even when the command exits unsuccessfully. The recorded run exited 1. Its shortened timer control was rejected after 12 ticks. The one-second idle admission target and 100-tick floor are unchanged. The two split runs kept requests active, so the waiter could spend more than a second in the queue.

```sh
dotnet build examples/csharp -c Release
work=$(mktemp -d)
python tools/netns.py python -u -m tests.library.busy_progress --keep "$work/progress"
python -u -m tests.library.busy_progress --replay "$work/progress"
```
