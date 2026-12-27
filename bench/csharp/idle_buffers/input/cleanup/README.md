# What happens if a replacement rent fails?

The [zero-byte wait experiment](../) returns its input array while
waiting on the socket. The connection can still own two other arrays.
After a split request and a small reply, one holds a line and one
holds response storage. The earlier cleanup treated an empty input
field as evidence that disposal had already finished.

[The regression](run.py) builds two disposable .NET 11 libraries.
A scripted [peer](Peer.cs.in) splits the first GET after its first
byte, checks the 200 reply and suspends at the next readiness wait.
At that point the input has been returned. The other two arrays must
still be held. The test resumes the wait, either allowing a replacement
or throwing at the replacement rent. It calls Dispose twice.

| Path | Input returns | Split line returns | Response returns |
|---|---:|---:|---:|
| Normal EOF, either build | 2 | 1 | 1 |
| Failed rent, original | 1 | **0** | **0** |
| Failed rent, corrected | 1 | 1 | 1 |

The [correction](../build.py) returns each array independently and
clears its field. The input return on the failure path happened before
suspension. All returns must request clearing. The regression requires
the original shortfall and the corrected counts. A separate
[loopback audit](../audit.py) checks the clear-request mutation,
retirement and reuse. The [current reader](../../../../../src/csharp/Wire.cs) releases all three
buffers before awaiting a suspended idle read and rents on demand.

[Lean](Dispose.lean) checks any subset of the three leases and any
number of further disposals. It assumes exclusive ownership, no pending
I/O and successful returns. A failed rent must issue no lease. The model
does not verify compiled C# or the pool. The scripted exception targets
one operation. Real process-wide memory exhaustion could also disrupt
the test harness and cleanup.

From the repository root with the pinned toolchains on PATH, run

```sh
source env.sh
lean -DwarningAsError=true bench/csharp/idle_buffers/input/cleanup/Dispose.lean
python -m bench.csharp.idle_buffers.input.cleanup.run "$(mktemp -d)"
```
