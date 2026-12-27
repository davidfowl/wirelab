# Does one receive make the C# server faster?

**Keep the zero-byte read.** Giving the Linux watcher a
[LateBuffer](../../../../../src/csharp/LateBuffer.cs) halved receive calls
on warmed connections. In three paired rounds it cost 1.7% more CPU
overall. Tail latency went up and memory stayed close to both controls.
This [experiment](late.patch) leaves the shipping listener unchanged.

## Who owns the input?

On [main](https://github.com/davidfowl/wirelab/blob/b71e003c/src/csharp/Wire.cs)
the next request starts with an empty read. If it suspends, the reader
can return the previous input, partial line and response arrays. A
positive-size receive follows when data arrives. Only that receive can
signal EOF.

The [client](../../../../clients/pool/) rents a buffer when the socket
asks for a span. We tried that on a warm server connection too.

1. Once the previous write completes and no unread suffix remains,
   Wire hands its input array to the watcher. The worker can return
   the other two arrays if the new read suspends.
2. The watcher tries a receive only when it has a hint. A short read
   can consume all available input. A stale hint can lead to WouldBlock.
   Before sleeping, the watcher returns any unused array in either case.
3. An actual receive asks for a span, renting only if needed. The
   worker takes ownership back in a finally block before any retry
   under the original deadline. Portable sockets keep their empty read.

On a new Linux connection the first hint is set. An empty socket
therefore costs one rent and return even if no request ever arrives.
The [earlier direct experiment](../receive/) used its own buffer
handoff and kept the first empty read. The two runs used different
revisions and machines may have differed in load.

## Three rounds with 1,000 sockets

The [store](trials.jsonl) served **2,592,000 checked timed GETs**.
Each process served three groups of 1,000 fresh connections. Each
connection had one warmup followed by 96 waves on the original sockets.
Launch positions rotated. Repeat is the exact stock executable.
The same four-CPU quota covered the load driver and server.

| .NET 11 JIT | CPU µs/GET | GET/s | Release p99 ms | Dispatch p99 ms | Exchange p99 ms | Last reply PSS MiB |
|---|---:|---:|---:|---:|---:|---:|
| Stock | 20.09 | 97,059 | 17.99 | 6.71 | 14.22 | 79.38 |
| LateBuffer | 19.44 | 101,737 | 22.26 | 6.75 | 16.15 | 79.92 |
| Repeat | 18.15 | 114,880 | 14.34 | 6.48 | 11.89 | 81.22 |

CPU divides total server CPU time by checked GETs. Other columns are
medians of nine group measurements per row. Release starts at the
wave barrier. Dispatch ends when the client starts writing. Exchange
then runs through response validation. Percentiles cannot be added.
The spread between identical builds rules out a speed ranking.

The candidate used 1.004, 1.044 and 1.006 times the mean control CPU in
each round. The first group cost 7.2% more across launches. Later groups
cost 2.4% less. The [quiet run](idle.jsonl) found 40.89, 40.74 and
40.91 MiB median proportional set size between GETs. The
[first idle pass](overlap.jsonl) overlapped a build and tracing. We
kept it separately and repeated all nine launches.

### Where the extra receive went

In a separate [strace capture](calls.jsonl) 32 warmed sockets each
served 20 GETs. Both stock launches made 1,280 recvfrom calls. Both
candidate launches made 640. Every launch made 640 sendto calls.
The [first capture](incomplete.jsonl) counted only 639 sends in one
launch despite 640 checked replies. The [validator](test_late.py)
rejects it. We repeated the whole trace without changing the binary.

### Does response size matter?

[Four senders](prompt.jsonl) rotated through 1,000 sockets with
disjoint server and driver CPU sets. Each of 18 launches served 12,000
warmups, 20,000 timed GETs and one final check per socket without
redials. The application returns a constant body. These are medians
of three launches for each size and build.

| Body | Build | CPU µs/GET | Allocated B/GET | p99 µs | GET/s |
|---|---|---:|---:|---:|---:|
| 3 B | Stock | 25.80 | 384.40 | 346.6 | 40,904 |
| | LateBuffer | 24.14 | 393.24 | 256.9 | 42,856 |
| | Repeat | 24.57 | 385.98 | 270.1 | 41,005 |
| 64 KiB | Stock | 64.59 | 393.33 | 712.1 | 23,284 |
| | LateBuffer | 60.75 | 397.86 | 791.0 | 23,494 |
| | Repeat | 60.21 | 394.49 | 1,098.8 | 23,591 |

The candidate allocated more than the paired mean in all six
comparisons. This counter measures allocation across the process.
It cannot attribute the difference to a particular object.

## What happens when a slot is retired?

The [TLA+ model](Late.tla) extends [Receive](../receive/model/).
TLC 2.19 checked 64 distinct states with deadlock checking enabled.
One warm socket can receive a single nonempty prefix, one real report,
one stale report and one idle cancellation. Weak fairness covers the
worker and delivery of a pending report. Quiet waits may stutter.
The last sample ends the model’s arrival window. The model assumes one
reader, a live deadline, accurate availability and successful pool and
socket operations. It abstracts the slot selection and the client
waiting for that slot. It does not prove the C# code, bound elapsed
time or cover input after the last empty sample.

| Deliberate change | Counterexample |
|---|---|
| Hold the old lease | Arming leaves a rented array |
| Drop an early report | Data stays queued while the reader sleeps |
| Forget to take the input | The parser receives no lease |
| Skip the last sample | Cancellation closes with queued data |

The [loopback test](leases.py) forces the last case using the
[one-byte schedule](../../../../../tests/server/admission/recheck/).
The server fills its only slot. A second client queues. After the
worker observes cancellation the first client sends just G. The test
holds the worker until that byte is available. Only after observing
a one-byte retry does the client send the suffix. Both clients get
their responses. Skipping the sample produces EOF for the owner while
the waiter still succeeds. Only the ordering at the sample matters
here. TLC also found a trace where the byte arrived before cancellation.

Three runs checked both outcomes, shutdown, stale hints and a report
during arming. The diagnostic pool tracked individual arrays. Each
quiet wait held zero leases. Omitting the clear request and retaining
a lease after a stale retry both failed at the first wait. The tracker
always clears actual returns, even for the omitted-clear control.
The stores also passed split and pipelined requests, replacement,
length checks and Lean-generated histories. The new reader remains
experimental under [#296](https://github.com/davidfowl/wirelab/issues/296).

## Reproduce

From the repository root use Linux x64, .NET 11.0.101, Go, Lean 4.19,
strace, Java and the pinned TLC jar. Build outside the network namespace.

```bash
set -e
source env.sh
mod=bench.deployment.heap.sustained.late
python -B -m "$mod.report"
python -B -m unittest "$mod.test_late"
python -B -m "$mod.model" /path/to/tla2tools.jar

work=$(mktemp -d)
python -B -m "$mod.build" "$work"
python -B -m "$mod.leases" --build "$work"
python tools/netns.py python -B -m "$mod.leases" "$work"
for mode in check calls trials prompt idle; do
    python tools/netns.py python -B -m "$mod.run" "$work" "$mode"
done
python -B -m "$mod.report" "$work"
```

Use the same public listener checks on the patched copy.

```bash
root="$work/sources/late"
git archive b71e003c tests/library/csharp | tar -x -C "$root"
dotnet build "$root/tests/library/csharp" -c Release --disable-build-servers
dll="$root/tests/library/csharp/bin/Release/net11.0/Checks.dll"
python tools/netns.py dotnet "$dll" watch
python tools/netns.py dotnet "$dll" watch portable
```
