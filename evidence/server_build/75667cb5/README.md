# Server RC2

**Hold for release.** The [independent review](review/) confirmed the
server files and reproduced all 42 admission and pressure schedules.
The [clean-machine verification](https://github.com/davidfowl/wirelab/actions/runs/52645763327)
stopped when the C# listener simulation failed to compile. The later
test fix is outside [75667cb5](https://github.com/davidfowl/wirelab/tree/75667cb571a8f8fa99d47833510e2714583e484d).
[RC1](../819e2e5d/) missed a C# time limit once at shutdown, and we still
cannot say why.

RC2 covers the C#, Blood and native Rattle server libraries on Linux x86-64.
It does not cover Native AOT, the C17 server, HTTPS or any deployment.

## What did we run?

| Check | Result |
|---|---|
| [Two builds of each server on GitHub](https://github.com/davidfowl/wirelab/actions/runs/52603273178), in fresh trees on Ubuntu 24.04 | Identical files in each pair: [C#](dotnet.json), [Blood](blood.json), [Rattle](rattle.json) |
| Rattle on a third machine | The same three programs, byte for byte |
| [The server suite](../README.md#what-runs-in-each-build) on all six trees | 3,908 of 3,908 schedules on each |
| [Every profile of the kit](project.json), clients included | 59,613 schedules passed, including 30 on client-only fixtures |
| Our three clients against our three servers | All nine pairs, with trailers, CONNECT and upgrades |
| [Blood when full](../../../tests/server/admission/handover/window#test-a-new-blood-build) | 14 of 14 checks, three times. RC1 passed 8 of 15 |
| C# shutdown, 24 schedules a run | 5 of 5 runs on idle CPUs and 15 of 15 with four busy loops on four CPUs |

The last four rows ran in a cloud container on the files that GitHub built, with their digests checked before
and after. The clients were built there from the same commit.

[The subsequent proxy run](interop/) matched all 33 nginx CONNECT outcomes.
All nine client/server pairs completed a counted Upgrade echo three times
through both Go and nginx. With early FIN, Go returned 18/18 full echoes
and nginx 2/18.

The [seven-origin comparison](interop/origins/) passed all 595 store
cases and 627 client replays, including 126 early EOF controls.
The deployment path remains open.

## Is the C# shutdown miss gone?

**We cannot tell.** RC1 passes the same 15 of 15 runs under the same busy loops. This load does not bring the
miss out, so passing it says nothing about the cause.

RC1 missed `shutdown.read.expire` while compilers ran. So we ran that one case with three compile jobs in a
loop, RC1 and RC2 in turn, 200 times each. Neither missed the limit of 1,350 ms. The slowest took 1,212 ms on
RC1 and 1,142 ms on RC2, against medians of 1,028 and 1,031. We stop here. More runs of this kind cannot tell
the two apart. If it happens again, [the kit's report](../../../conformance/shutdown.py) holds the
observer's times.

Since RC1 the end of the grace period has
[a thread of its own](../../../spec/SHUTDOWN.md), which removes one way to be late. RC1's report does not show
that this was the way.

## Can a new client wait more than a second for Blood?

Yes, in one case. When eight unfinished requests hold all eight places, a new client's reply took up to
1,009 ms from its first attempt. Nobody can be let in before a place is free, and from there it took under
2 ms. [The rule](../../../spec/CONNECTIONS.md#what-waits-when-the-listener-is-full) counts from the free place.

## How to repeat

Start [the release build](../../../docs/guide.md#a-release-candidate-in-ci) with the full commit. It compares
its digests with the records here. For the other rows put its files into a checkout of the commit, build the
clients there, and run these inside `python3 tools/netns.py`.

```sh
python3 -Bu -m tests.server.admission.handover.window.qualify examples/blood/hello
python3 -B conformance/run.py shutdown -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --shutdown
python3 -Bu -m tests.library.clients
python3 -Bu -m tests.library.upload_trailers
python3 -Bu -m tests.library.handoff
python3 -B conformance/suite.py conformance/project.json --require-all-for ".NET 11" \
    --require-all-for Blood --require-all-for "Native Rattle"
```
