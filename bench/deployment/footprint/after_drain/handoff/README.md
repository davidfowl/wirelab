# Can we shorten the accepted socket's lifetime?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Earlier heap walk](../) · [Recovery check](#which-failures-should-retry) ·
[Reproduce](#reproduce)

**Keep the existing C# listener.** A shorter scope for the accepted
socket eliminated 1,001 direct references from suspended slots after
1,000 clients left. The setup PUT accounts for the extra socket. With
fresh connections the server used less resident memory in every round
but missed the CPU target. This experiment uses .NET 11 JIT only.

The [follow-up with a dedicated client CPU](split/) repeats the fresh
connection comparison on JIT and Native AOT, connects the recovery
rule to a native consumer and examines GC behavior after drain.

## Which failures should retry?

Consider a listener with one slot. A transient allocation failure can
happen while waiting for the next client or while setting up the HTTP
session after accepting it. The exception type can be identical. The
first failure needs an accept retry. For the second, the host should
learn of the failed connection and the next peer should make progress.

The stock method has separate exception handlers. The accepted socket
local spans both regions. A suspended accept retained the old socket
after disposal. The [first experiment](../clear.patch) initialized the
local to null each time around the loop.

We tried passing the result directly into a nested call,
`await Serve(await listener.AcceptAsync(accepting))`. Handling session
errors inside `Serve` removed the observed direct references, but it
also put the call itself inside the accept error filters. We dropped
that version before timing it.

The [measured change](direct.patch) scopes the local to a single
`try` block. The boolean changes which catches can run as soon as
`AcceptAsync` succeeds. It also guards cleanup. Socket disposal stays
inside `Serve`, the callback stays in the caller, and only an admitted
peer releases an idle slot and its address reservation. Capacity,
retry delay, deadlines, request handling and the public API stay fixed.

### Can the next GET succeed while the server gets the error wrong?

The [consumer](Control/Program.cs) borrows a listener and limits it to
one connection and one peer per address. Its clock throws a simulated
`OutOfMemoryException` when the session requests a disabled timer. The
error callback waits for the client to observe EOF, then throws. The
client on the next connection must get a complete 204. Graceful stop
must leave the borrowed listener bound.

| Build | Error callbacks | Accept retry timers | Completed requests |
| --- | ---: | ---: | ---: |
| Stock | 1 | 0 | 1 |
| Scoped local | 1 | 0 | 1 |
| Remove the phase check from the retry filter | 0 | 1 | 1 |

The [Vigil model](../../../../../vigil/models/accept_retry.vigil)
checks one failure, one place and one replacement. Five scenarios
explore four states each. Three deliberate mistakes exchange the two
failure policies or lose the place. The [observations](retry.trace)
give final counters for the session fault only. They establish no
timing or order of events. The injection depends on which timer the
session requests first. It does not induce memory pressure.

The [public checks](check.py) also exercise accept failures, timer
refusal, recovery, stop, request and response lifetimes, and progress
when other connections are parked. The [original scenario](../../../../../vigil/models/previous_peer.vigil)
checks [16 traces](observed.trace) derived from JIT heap snapshots.
The expected stock violation stays visible.

## What remained after disconnect?

The [60 snapshots](heap.jsonl) repeat the [original heap census](../)
at startup, after drain and after graceful stop. Two full collections
precede each snapshot. The two orders use separate processes.

| Capacity | Clients × groups | Stock frames holding a disposed socket | Scoped | Collected heap saved in bytes, first / reverse |
| ---: | ---: | ---: | ---: | ---: |
| 8 | 4 × 1 | 5 | 0 | 47,320 / −15,110 |
| 1,024 | None | 0 | 0 | −8,470 / 498 |
| 1,024 | 4 × 1 | 5 | 0 | 18,786 / 2,076 |
| 1,024 | 4 × 250 | 1,001 | 0 | 472,678 / 465,818 |
| 1,024 | 1,000 × 1 | 1,001 | 0 | 469,980 / 460,492 |

The exact one-socket reference count is a property of the measured
builds and assignment histories. The JIT can change what it saves.
All eight loaded snapshots of the candidate still had one disposed
socket elsewhere in the heap. The number of pooled arrays also varied.
Reducing the count of directly retained sockets does not guarantee
that a particular amount of memory becomes available to the OS.

### Does the server allocate less?

[Eight more launches](allocations.jsonl) used the same measured
libraries with allocation counters. After one setup PUT and 2,000
warmup GETs, four clients each made 500 requests or 2,000 clients each
made one. Each measurement started and ended with zero peers. We kept
the GET bytes identical and waited for EOF. No collection was forced.

Subtract the persistent run's allocated bytes from the fresh run's
and divide by 1,996 extra connections. The first order gave 3,830.32
bytes per additional connection on stock and 3,830.01 on the candidate.
In reverse it was 3,817.83 and 3,828.83. **No consistent allocation
saving.** The estimate includes setup and teardown. Sampling an idle
interval alone cost 448–6,664 bytes. We did not subtract that interval.

## What did ordinary processes cost?

[All 54 trials](timing.jsonl) followed the [original schedule](../#should-we-ship-the-change).
Four senders checked 7,092,000 three-byte GETs including warmup.
The 1,512,000 measured GETs used 1,024 slots and the same CPU set
for server and driver. We rotated all six orders of stock, candidate
and a second copy of stock. Each percentage is the median change
against the mean of the two controls in the same round.

| Clients | Server CPU per GET | PSS | Client p99 | GET/s | PSS below both controls |
| --- | ---: | ---: | ---: | ---: | ---: |
| 4 persistent | −4.42% | +2.44% | −5.90% | +0.86% | 0/6 |
| 1,000 persistent | −2.31% | +0.18% | −9.57% | +7.75% | 1/6 |
| 4 fresh | +2.89% | −7.50% | +22.38% | −2.79% | 6/6 |

Raw medians are in stock / candidate / stock repeat order.

| Clients | CPU µs/GET | PSS MiB | p99 µs | GET/s |
| --- | ---: | ---: | ---: | ---: |
| 4 persistent | 12.83 / 12.81 / 11.31 | 76.23 / 78.16 / 69.80 | 175 / 156 / 181 | 98,460 / 99,340 / 101,966 |
| 1,000 persistent | 11.31 / 10.76 / 11.80 | 52.46 / 52.68 / 52.17 | 163 / 172 / 205 | 74,737 / 75,887 / 70,464 |
| 4 fresh | 157.63 / 152.44 / 144.82 | 58.29 / 54.28 / 58.38 | 1,431 / 1,802 / 1,575 | 8,931 / 8,986 / 9,674 |

PSS measures the process share of resident pages at the last client
barrier. It excludes kernel socket memory. The server process clock
includes all its threads. Client p99 starts at the write and includes
checking the body. This closed-loop workload gives no scheduled latency.

The two stock CPU readings differed by up to 62.90% of their mean
with four persistent clients. On fresh connections stock p99 spread
reached 104.14%. No timed reconnect occurred in the 1,000-client case.
The CPU differences there cannot measure work per new connection.
The original no-increase CPU target still applies. Repeat on a quieter
host with longer windows and separate client CPUs before attributing
latency or CPU changes to the code.

## Reproduce

Run from the root on Linux x64 with the [same prerequisites](../#reproduce).
The stock library is byte-identical to the earlier JIT control.
The host with counters and the ordinary host use identical library
bytes for each arm. Legacy harness labels `clear`, `four` and
`scratch` refer to the scoped handoff in this directory. The initial
one-line change has its own results in the parent directory.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=4
umask 077
ulimit -c 0
d=bench/deployment/footprint/after_drain
m=bench.deployment.footprint.after_drain

# Replay without dumps or listeners.
bash scripts/ci/vigil.sh
vigil/bin/vigil mutants vigil/models/accept_retry.vigil
python -B -m "$m.handoff.report"
python -B -m unittest "$m.handoff.test_report" "$m.handoff.test_allocations" "$m.test_report"

# Fresh, disposable exports at 3623a499. Keep timing separate from other work.
work=$(mktemp -d)
bash "$d/build.sh" "$work/stock" stock
bash "$d/build.sh" "$work/clear" handoff
taskset -c 0-3 python -B -m "$m.capture" "$work"
taskset -c 0-3 python -B -m "$m.handoff.allocations" --capture "$work"
bash "$d/time.sh" "$work"
python -B -m "$m.report" "$work" "$work/observed.trace"
python -B -m "$m.handoff.check" "$work"
python -B -m "$m.handoff.report" "$work"
```

Use `python tools/netns.py` for listener checks where available. This
host used loopback with the port lock for fixed benchmark ports.
Reviewer `admission_gap_reviewer` independently recomputed the results
from [6331bfed](https://github.com/davidfowl/wirelab/commit/6331bfed),
matched the artifacts to the original captures and replayed both
Vigil traces. The tests leave the compiler, runtime, timer injection
point and unsampled schedules outside their guarantees.
