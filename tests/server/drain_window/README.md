# Who owns a buffer after FIN?

[Listener](../../../src/csharp/Server.cs) · [Connection policy](../../../spec/CONNECTIONS.md#what-can-a-half-closed-c-connection-keep) · [Memory target](https://github.com/davidfowl/wirelab/issues/296)

The C# listener used to rent 8 KiB immediately after shutting down
sends, even with no more input. At 1,000 simultaneous drains that ties
up 7.81 MiB of requested capacity until EOF or cancellation. These
connections have finished HTTP. They are separate from idle keep-alive
clients and from the 1,000 active clients in the release comparison.

```mermaid
flowchart LR
  FIN --> W[Wait without an array]
  W -->|Ready| R[Rent 8 KiB]
  R --> D[Read and discard]
  D -->|Full and more queued| D
  D -->|Other data| F[Clear and return]
  F --> W
  D -->|EOF or error| E[Clear and return, close]
  W -->|Abort or deadline| C[Close]
```

A zero result from an empty read means we can try receiving. Only a
positive-capacity receive can establish EOF. The deadline starts once.
If readiness proves stale, the positive read owns its window until it
settles. The application never receives another request on this socket.

## What do the checks establish?

[The live observer](check.py) instruments just the discard operations
in a temporary copy of the library. On the Linux watch and portable
NetworkStream it serves two requests, observes FIN, then sends 0, 1,
8,191, 8,192, 8,193 or 16,385 bytes. Each size ends with client EOF
or cancellation while waiting. Two more cases inject a readiness
signal without data, then cancel a real suspended positive read.

* The [probe](../../../bench/deployment/footprint/board/drain/fixture/Probe.cs.in)
  checks which array was read and returned. The observer checks the
  requested clearing flag, exact byte counts and permission to reuse.
* [Vigil](../../../spec/vigil/discard_window.vigil) checks lease order,
  including return after cancellation. The ticks encode order only.
* [Lean](../../../bench/deployment/footprint/board/drain/Window.lean)
  checks the 12 successful read sequences with `Drain.valid`. Its
  `consumed` theorem assumes an ordered stream and a trustworthy EOF.
  The old model's clearing calculation assumes one long lease and does
  not apply here.

## What changed under pressure?

The [first version](deferred.patch) returned the array after each
positive read. [Six paired rounds](deferred.jsonl) reduced process PSS
by 19.95% while paused after FIN and 20.21% after sending one late
byte. Median paired server CPU rose 10.25% at 64 KiB of late input.
A full read now reuses the same array while more data is already queued.

The [revised loop](burst.jsonl) used less proportional set size
than both original processes in all six rounds at both pauses.
The table gives medians by build. The last column compares the new
build with the mean of both originals within each round, then takes
the median of those six changes.

| Observation | Original | Reuse queued window | Original again | Paired change |
| --- | ---: | ---: | ---: | ---: |
| After FIN, MiB | 52.30 | 41.49 | 52.05 | −20.30% |
| One late byte sent per peer, MiB | 52.46 | 41.88 | 52.13 | −19.81% |
| CPU per connection, no late data, µs | 238.97 | 197.64 | 285.77 | −43.19% |
| 256 late bytes, µs | 278.27 | 174.82 | 229.63 | −27.10% |
| 8,193 late bytes, µs | 200.86 | 172.53 | 210.41 | −16.45% |
| 65,536 late bytes, µs | 232.99 | 193.73 | 214.64 | −17.22% |

**The CPU result is noisy.** For the equal mix the changes ranged
from −72.6% to +27.3%. Releasing all 1,000 peers together cost less
CPU than both controls in only one round. Keep the memory improvement
without claiming a speedup.

[Each run](measure.py) used .NET 11.0.101 SDK on Linux x64 with server
GC. The server ran on CPUs 0–1 and the eight client threads on CPU 4.
Each process handled 200 warmup GETs and 200 at each late-input size
in rotating order. All 18,000 exchanges per experiment completed.
Server CPU includes setup of each connection, a checked 1 KiB GET,
close, JIT and background work.

A separate cohort then held 1,000 connections after FIN. The task
board used 1,024 slots and a 30-second drain timeout so every client
could reach both sampling points. The default remains 100 ms. Each
sample required 1,000 non-listening sockets outside ESTABLISHED.
Sending a byte does not confirm its consumption. PSS covers the whole
process including shared pages. It cannot identify which allocations
account for the difference. Neither sample measures managed allocation
rate or ordinary keep-alive memory. Cancellation after an additional
queued read starts is modelled only.

## How to reproduce

From the repository root on Linux x64, build Vigil and use the pinned
.NET 11 SDK and Lean. The replay uses archived numbers. The live lease
test builds the current server. The measurement exports [the original
build](https://github.com/davidfowl/wirelab/tree/ddeb4340) and replaces
only `Server.cs` for the candidate. The same task board options apply
to both. Keep CPUs 0, 1 and 4 available and run without other builds.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=4
bash scripts/ci/vigil.sh
vigil/bin/vigil mutants spec/vigil/discard_window.vigil
python -B -m tests.server.drain_window.check
python -B -m tests.server.drain_window.report
python -B -m tests.server.drain_window.measure --first > first.jsonl
python -B -m tests.server.drain_window.measure > burst.jsonl
```
