# Where does the first queued GET wait on Linux?

## Expectation before measurement

Keep [listener registration and ownership](../../../../../../spec/SHUTDOWN.md)
and the [cold driver](../cold/). Each fresh 128-slot process must
dispatch all queued requests exactly once and return the expected
HTTP/1.1 200 response, Date, two payload bytes and EOF (RFC 9112 §6.3).
The front request is the one with Host head. Its slot must observe
accept, stream setup and session entry in that order before its handler.
The local startup budget in [#234](https://github.com/davidfowl/wirelab/issues/234)
remains open.

Compare the default Linux watch against each of two alternatives on
disposable copies. The portable switch selects NetworkStream. Preparing
the shared watch before offering the listener might reduce first-client
wait by moving initialization earlier. Count that work from spawn.
Require the front slot to confirm the actual transport. Keep server CPU
and last handler separate from client CPU and reader scheduling.
Use the existing six rotated triples of five fresh processes per arm,
both reader placements and queues of one and 128. Omit empty queues
because there is no front slot. Require each difference against both
controls to exceed their spread. Retain the shipping choice unless
first reply improves repeatedly without shifting work to startup or
delaying the last handler. This is a startup test, not sustained load.

## Decision

Keep the default. In [720 fresh processes](launch.jsonl), only one
of the 48 matched groups improved client wait, spawn to reply and last
handler together. It was the early watch with one queued client and a
separate reader. No such improvement occurred with a full queue.

Each entry below counts lower / higher / unclear against two matched
default batches in 24 groups. The totals use individual trial clocks
and compare five-process medians. Lower is better.

| Clock | Portable sockets | Initialize the watch before offering the listener |
|---|---:|---:|
| Accept return to session entry | 17 / 0 / 7 | 13 / 0 / 11 |
| Front send to exact reply | 1 / 2 / 21 | 4 / 3 / 17 |
| Process launch to exact reply | 1 / 4 / 19 | 2 / 6 / 16 |
| Listen to last handler | 1 / 2 / 21 | 4 / 2 / 18 |
| Server process CPU | 2 / 6 / 16 | 1 / 8 / 15 |
| Client CPU | 1 / 8 / 15 | 3 / 6 / 15 |
| Reader runnable wait | 2 / 2 / 20 | 3 / 2 / 19 |

**Why keep the controls separate?** For 128 clients with a separate
reader, median accept to session went from 36.26 to 9.36 ms for portable
sockets and 22.73 to 7.27 ms for early initialization. Even the defaults
differed substantially as other builds finished. With early initialization
the median wait after send fell from 138.14 to 119.27 ms, while p95 rose
from 508.25 to 663.22 ms. The p95 from spawn rose from 864.05 to 1,312.18
ms. No ranking or qualification follows from this shared host. A dedicated
host would help distinguish startup costs from competition for CPU.

At 58d362b1 the server sources matched ad40fd5c. All 46,440 queued
GETs passed the original complete response and EOF checks. No reader
accounting sum exceeded its interval. Codex reviewer blood_progress
built the same revision separately and repeated the 16 smoke processes,
checking 1,032 dispatches, transport selection, clocks and both reader
placements. That repeat did not measure the full matrix. Linux denied
network namespaces so these checks used exclusive ephemeral loopback.
Server CPUs were 0 and 1, with reader CPUs 0 and 1 or 2 and 3.

On the ordinary .NET 11 Release build the separate public server suite
on CPUs 0 and 1 stopped the shutdown profile after 20 passes. Reader
setup consumed the required deadline separation in
`shutdown.olderFixed.finish`. That first run remains inconclusive.
The unchanged command on CPUs 3 and 4 passed all 24 shutdown schedules,
350 other server schedules, 3,486 handoffs and 48 request-body cases.
Client profiles were outside this run. This check exercises the stock
build, not either experimental startup choice.

## What the clocks mean

The [build](build.py) edits a disposable copy of
[Server.cs](../../../../../../src/csharp/Server.cs). It timestamps the
return from AcceptAsync and both sides of SocketWatch.TryOpen, then
entry to RunAsync. The timestamp just before RunAsync includes creation
of the portable stream when applicable. The application reads those
marks from its own idle slot when it sees the front authority. The
watch flag comes from the stream selected on that slot. The early host
reads SocketWatch.Shared before opening the listener and checks for a
non-null result. That cannot establish when either watch thread ran.
With 128 queued connections another worker can initialize the watch.
The first slot to run need not serve the front request.

[Capture](capture.py) reuses the cold driver's socket and wire checks.
The client records receipt before Date validation. The first recv has
a surrounding interval that includes scheduler accounting reads and
response validation. The Linux thread counters are sampled inside this
interval. Runnable wait can be zero, including with accounting disabled.
Replay records any CPU plus runnable time above the interval and keeps
the sample. It never subtracts reader time from a server duration.
Client CPU covers the driver through the closed handshake. Server CPU
covers the process up to sampling before JSON output. It includes JIT
work and is sensitive to the runtime's CPU counter resolution.

[Launch.lean](Launch.lean) checks the strict spread comparison used by
[the earlier driver](../placement.py) on four metrics in every triple.
It proves when earlier completion measured from send also improves the
interval from spawn for a pair of individual observations. Each metric
uses its own medians. Adding medians would lose the pairing.
The existing [reader model](../first_accept/followers/reader/wait/model/)
permits server progress before the ordinary reader reaches recv.
Only the ordinary release order applies here. The
[socket model](../../../../../../tla/SocketWatch.tla) abstracts queue
handoff and takeover. Neither proves a startup time or a kernel event.
The temporary edits leave those concurrency protocols unchanged.

## Reproduce

From the root of 58d362b1 for capture, use .NET SDK 11.0.101 on Linux
x86-64 with CPUs 0 to 3 available. Use the revision containing this
README for replay. The checks assume the same monotonic clock in the
host and client. The driver hashes both DLLs after every launch.
Changing both files consistently before the first sample remains
undetectable from hash continuity alone.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
m=tests.server.shutdown.slot_start.front
out=$(mktemp -d)
python -B -m "$m.watch.build" "$out/tree"
bin="$out/tree/tests/server/shutdown/slot_start/front/cold/bin/Release/net11.0"
python tools/netns.py python -B -m "$m.watch.capture" "$bin" --smoke > "$out/smoke.jsonl"
python tools/netns.py python -B -m "$m.watch.capture" "$bin" > "$out/launch.jsonl"
python -B -m "$m.watch.replay" "$out/launch.jsonl"
python -B -m unittest "$m.watch.test_watch" "$m.cold.test_replay"
python -B -m "$m.first_accept.followers.reader.wait.model.check"
python -B -u tla/check-socket-watch.py
```

The smoke run has only 16 processes. Replay requires the full matrix.
