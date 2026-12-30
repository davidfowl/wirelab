[Application receipts](../) / [Operations #10](https://github.com/davidfowl/wirelab/issues/10) / [#466](https://github.com/davidfowl/wirelab/issues/466)

# When can we stop the old process?

**Wait for every connection in this test to use the replacement.**
Each client has one request outstanding at most. If it can send a
new POST after the switch and read the reply from the replacement,
it has already read the last reply it needed from the old process.
One client doing that tells us nothing about the other 23.

The [earlier supervisor](../) lost seven first GETs in 3,051 attempts.
This time [nginx](nginx.conf.in) holds the downstream connections and
opens a separate connection to the selected origin for each request.
The [previous two-origin experiment](../../canary/versions/) kept both
processes running throughout and served only GETs.

## Did anyone lose their first reply?

**All 135 first GETs succeeded.** All 72 persistent connections survived
20 switches each. Another 63 connections each made one GET. The client
checked 32,935 replies and all 16,417 POST IDs matched exactly one
receipt in the expected process. All 63 processes drained.

| Application | Total public replies | POST receipts | POSTs outstanding at a switch | Longest wait for all 24 new POST replies | Longest stop to exit |
|---|---:|---:|---:|---:|---:|
| [C#](dotnet.json) | 13,467 | 6,718 | 25 | 189.8 ms | 127.9 ms |
| [Blood](blood.json) | 9,304 | 4,633 | 28 | 683.7 ms | 147.5 ms |
| [Native Rattle](rattle.json) | 10,164 | 5,066 | 24 | 809.9 ms | 43.8 ms |

The wait starts at the switch and includes the client's pause between
requests. Outstanding means the client started the POST and had yet to
finish reading. The server could already have answered.
Codex reviewer `switch_vigil` independently reconstructed the receipts
and found 156 requests outstanding across 12 of 60 switches. Of those,
127 reached the old process and 29 reached its replacement. The other
48 switches had no outstanding requests at the snapshot.

We ran once per application on 30 December 2026. The runs lasted 38.9, 25.4 and
27.6 seconds respectively, including startup. The amount of traffic
therefore differs. These results cannot rank performance.

## What does overlap cost?

| Application | Highest combined RSS sample | Most threads combined | Most descriptors combined |
|---|---:|---:|---:|
| C# | 82,644 KiB | 32 | 124 |
| Blood | 22,620 KiB | 136 | 32 |
| Native Rattle | 8,848 KiB | 132 | 16 |

Each column takes the largest sum of the two server processes across
20 switches. We sampled them in succession just before asking the old
one to stop. Shared pages can count twice. Samples can miss peaks.
These figures exclude nginx, the driver and kernel socket buffers.

## What counts as a switch?

1. Start the next server on its own loopback port. Require a complete
   readiness reply directly from that process. Keep traffic on the
   previous server until the reply arrives.
2. Change the nginx route with a file flag. A request already started
   can reach either version. Only a POST started **after** the change
   counts toward retirement. Require its reply on every one of the 24
   existing connections and a GET reply on a new connection.
3. Sample both processes, close the old server's control pipe, require
   a drained report within five seconds plus one second for observation
   and check its application records. Clients keep sending while the
   process exits. Allow at least one second on each version before the
   next replacement. Alternate ten promotions with ten rollbacks.

The [driver](run.py) alternates GETs and 9,000-byte POSTs with a 50 ms
pause after each reply. The application appends each POST ID in memory
before replying. Neither the clients nor nginx retry. Every public
connection starts with a GET. The private readiness request also counts
in the process's handler total. It is excluded from the edge totals.

## What can a reviewer replay?

The [checker](account.py) reconstructs the POST IDs from the per-client
counts for each process. Sequence numbers start at zero. Each odd
sequence is a POST with ID `24 × sequence + peer + 1`. The sorted list
must equal that process's receipts, including multiplicities. Moving an
ID to another run of the same version fails. At the switch, `sent` and
`done` bound the last request the old version could have served.

At capture, the driver checked each status, length and body. It joined
each reply to one nginx log entry by ID and checked method, connection,
sequence, upstream, statuses and byte count. The raw log and replies
were temporary. The saved JSON retains receipts, counts, process
samples and supervisor times in microseconds. Offline replay depends
on those capture checks.

[Vigil](../../../../spec/vigil/receipt_switch.vigil) explores two clients
and both response orders. Its controls retry a POST and retire the old
process too early. The [projection](../../../../spec/vigil/traces/receipt_switch.trace)
uses clients 0 and 1. Ticks give order only. Equal microsecond readings
use client order. The marks cannot establish the prior POST effects
or that a POST was in flight at every switch.

All 60 projections passed. Codex reviewer `switch_vigil` independently
checked the model at `bcb2e735` in a separate source tree. It explored
57 states, reached both completion orders and caught both controls.

## Where does this rule stop working?

The supervisor knows the full client set and observes replies. A real
proxy can have idle peers, new arrivals, pipelined requests and pooled
upstream connections. In that setting, count outstanding requests per
origin at the routing decision and wait for them to finish or expire.
A quiet client may never send a new POST. The in-memory receipt also
cannot establish a durable effect after a crash. Keep [#10](https://github.com/davidfowl/wirelab/issues/10)
open for the deployment supervisor and application transaction boundary.

## Repeat the rehearsal

On Linux x86-64, use Python 3.12, .NET 11, Blood 0.0.19 and native
Rattle. We used nginx 1.31.12. The [driver at bcb2e735](https://github.com/davidfowl/wirelab/tree/bcb2e7358893b55b7da0cb2d66fae005f87d4c2d/bench/rollout/receipts/edge)
ran in a private network namespace on two CPUs. Use the [receipt
application build steps](../#reproduce) with the following revisions in
place of the older pair, including in `build-dotnet.sh`.

| Role | Library revision |
|---|---|
| o | [36afed90a746b7d270e275e4166d9ff14231e6fb](../../../../evidence/server_build/36afed90/) |
| n | [b0365fd051553415589b684d309304e088642a87](../../../../evidence/server_build/b0365fd0/) |

The application sources match both revisions. For Rattle check that
`src/rattle` matches the newer revision before building. Include the
unchanged `grant` dependency with the other shared outputs. In the
Python build recipe use the following after building `:hello`.

```python
from pathlib import Path
from bench.rollout.rattle import build
import sys
build.SHARED += ("grant",)
build.pair(Path(sys.argv[1]), "36afed90a746b7d270e275e4166d9ff14231e6fb")
```

These are separate applications. Both C# Http11.dll hashes match the
release records. The Blood applications are byte-identical. Native
Rattle reuses unchanged dependencies and reruns the library proofs
and the application verdict. The measured hashes are in each record
under `builds`, application first and C# library second.

Use absolute paths for the two applications and nginx. Set `server`
to `C#`, `Blood` or `Rattle` and `out` to a new file for each run.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
python3 -B tools/netns.py taskset -c 0,1 python3 -B -m bench.rollout.receipts.edge.run \
  "$server" "$nginx" "$previous" "$candidate" "$out"
```

Check the saved runs from the repository root without starting a server.

```sh
python3 -B -m unittest bench.rollout.receipts.edge.test_account
python3 -B -m bench.rollout.receipts.edge.account | diff spec/vigil/traces/receipt_switch.trace -
vigil/bin/vigil judge spec/vigil/receipt_switch.vigil spec/vigil/traces/receipt_switch.trace --unit ms
```
