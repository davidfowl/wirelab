[RC8 resources](../) · [Plan](plan.json) · [Raw traffic and observations](traffic.jsonl)

# Can we see the cost of the buffered C# origin?

**The five-second control failed.** Both the new queue limit and the
existing demand limits caught misses. The [application budgets](../../../../../bench/soak/origin/#c-application-budgets)
were fixed at [759d8442](https://github.com/davidfowl/wirelab/commit/759d8442)
before this measurement on 31 December 2026. The shared host cannot
qualify this deployment.

| Measurement | Observed | Decision for this control |
|---|---:|---|
| Steady offers at 100/s | 400 checked, 3 uploads refused, 97 skipped | Miss. 36 skips while busy, 61 while free |
| Scheduled to verified p99 | 684.59 ms | Over 100 ms |
| Completed connections waiting for accept | 58 at peak | Over 56 |
| Open descriptors | 51 → 117 peak → 51 | Within 448 |
| Socket descriptors | 2 → 66 peak → 2 | At the allowance of 64 extra |
| Listen drops and overflows | 0 increase | No observed drop |
| Threads | 17 → 26 peak → 25 | No quiet-period conclusion |
| Fresh GET, all credit, idle sockets | 1,720 ms after cutoff | Within five seconds |
| Estimated managed allocation above payload | 64.31 KiB per checked steady response | Below 96 KiB at half load |

The [split host](../../../../../bench/soak/origin/split/host.py)
started the unchanged first [load application](../../load/dotnet.json)
with 64 slots, 32 MiB of upload credit and a 96 MiB GC limit.
The driver ran in a separate process on the same two shared CPUs.
nginx recorded 403 matching attempts. The origin drained.
The 23 queue samples had a maximum observation gap of 929.99 ms.
The peak queue sample began 1.22 seconds after the scheduled start.
It cannot tell us how long a particular connection waited.

**Effective backlog unknown.** Linux reported a system limit of 4,096.
The application requests 1,024. The local `ss` reported a listen
limit of zero both times. It also returned zero on separate loopback
sockets configured with 64 and 1,024. The scorer keeps that check
open. The peak of 58 came independently from the listening socket's
receive queue in `/proc`.

## What counts as allocation?

The [.NET 11 counter](../../../../../bench/soak/origin/split/Counter/Program.cs)
reported 525,136 bytes before and 99,408,408 after, a difference of
98,883,272 bytes or 241.41 KiB per checked steady response. The
[scorer](../../../../../bench/soak/origin/split/allocation.py) credited
5,431,519 steady upload bytes and 16 completed 4 MiB burst uploads.
Sixteen burst refusals earned no credit. That leaves 26,342,889 bytes
against an allowance of 39,321,600. All 766 background reset attempts
and both meter sessions can contribute to process cost. This metric
does not measure live objects, native allocations or quiet growth.

[Repeat the control](../../../../../bench/soak/origin/split/#how-do-we-check-the-c-application-limits)
or replay the saved files from the repository root. Expect exit 1.

```sh
python3 -B -m bench.soak.origin.split.application evidence/server_build/97696b55/resources/observed
```
