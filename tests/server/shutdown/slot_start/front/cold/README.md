# What does the first client of a fresh process pay?

## What gets timed?

The [earlier comparison](../PLACEMENT.md) discards five warmups to
isolate the listener gate. Here we start one .NET 11 process per sample
and keep the first request. The same [program](Program.cs) borrows a
new loopback listener with 128 slots in both cases.

- **Direct** offers the socket to the client immediately after setup.
- **Prepared** first serves one checked GET on a private socket with
  the same handler. It drains the listener, waits for the client to
  verify EOF and disposes the socket before offering the target port.

The [driver](run.py) queues zero, one or 128 GETs before the host calls
`ListenGracefullyAsync`. The first connection uses a distinct Host.
The client checks the status, date, length, body and EOF of every reply.
The host checks the call count, exactly one front handler for a nonempty
queue, and a graceful drain. An empty queue exercises launch and immediate
stop. It cannot show that a client would have been served.

| Interval | What it includes |
| --- | --- |
| Spawn to offer | Process startup and preparation before advertising the target port |
| Send to reply | From just before the first GET send through receipt of the complete first reply, including queueing the other GETs |
| Listen to reply | Same end, measured from just before the public call, excluding the work of filling the queue |
| Listen to last handler | Dispatch progress for the entire queue |
| Spawn to reply | From before starting taskset and dotnet, including all of the above |

CPU includes process startup through the post-drain sample. Managed
allocation counts all bytes allocated before the resource reads. Resident
and peak bytes come from the process after drain, before JSON reporting.
Neither measures retained live objects. The client CPU interval runs
from before spawning through the last EOF acknowledgement. CPU can
exceed elapsed time on two cores. The server clock and Python monotonic
clock must agree on Linux. [Replay](replay.py) checks message ordering
without assuming that Listen returns before a handler runs.

## Repeat

Linux x86-64, .NET SDK 11.0.101, runtime 11.0.1, CPUs 0–4 available
with four CPUs of quota. The server uses CPUs 0 and 1. The client uses
either the same pair or CPUs 2 and 3. Other jobs can run on this host.

Each group compares one prepared batch with two direct batches on the
same placement. Each batch has five fresh processes per queue size.
The prepared batch goes first, middle and last on both placements, then
the entire sequence runs in reverse. That gives 540 processes. Count a
change only if the prepared median beats or trails both direct medians
by more than the distance between them. This [existing rule](../PLACEMENT.md)
checks variation between identical builds. It gives no confidence level.
Report pooled medians and nearest-rank p95 separately from those decisions.

From the repository root, replay the saved series first. The last three
commands run a new comparison. Use a quiet host and keep the two binaries
unchanged during the run.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
pkg=tests.server.shutdown.slot_start.front.cold
d=tests/server/shutdown/slot_start/front/cold
python -B -m unittest "$pkg.test_replay"
python -B -m "$pkg.replay" "$d/first.jsonl"

dotnet build "$d" -c Release
python -B -m "$pkg.run" > /tmp/cold.jsonl
python -B -m "$pkg.replay" /tmp/cold.jsonl
```
