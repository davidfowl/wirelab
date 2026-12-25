[Connection policy](../../../../spec/CONNECTIONS.md) / [#152](https://github.com/davidfowl/http11/issues/152)

# Can the watcher reach a silent socket after 32 readable ones?

The listener is full. A new TCP client is waiting in its accept queue. Every slot entered its idle wait at the same instant. Each of the first peers has one `G` in the kernel receive buffer. The test holds their workers just before the receive call. The last peer is silent, with a real receive pending on its idle token.

| Readable peers | Total slots | First poll cancelling the silent receive at 7331e8a | With continuation |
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
git show 7331e8a:src/csharp/IdleSlots.cs > "$work/IdleSlots.cs"
dotnet build "$testdir" -c Release --artifacts-path "$work/old" \
  -p:IdleSlotsSource="$work/IdleSlots.cs"
python tools/netns.py dotnet "$work/old/bin/IdleSweep/release/IdleSweep.dll"
```
