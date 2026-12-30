# Did the POST run before the connection closed?

In [six runs](samples/) the probes recorded 22,912 POSTs. Each had
one validated reply. **576 other attempts got no reply and left no
record.** All were on reused connections. A client cannot see that
distinction. The [older trial](../#what-changes-when-the-supervisor-owns-the-port)
saved only totals, so its 274 unanswered POSTs remain unresolved.

Three runs still failed. Seven of 3,051 new connections got no first
GET reply, even though all 120 queued readiness requests succeeded.
Each library had one pass and one miss. Keep deployment open under
[#273](https://github.com/davidfowl/wirelab/issues/273).

In a [separate trial with nginx holding the client connections](edge/),
all 135 first GETs received replies. That supervisor knew every client
and waited for each to use the replacement before stopping the previous
process. The seven losses above still count for the original supervisor.

[What if one client never sends again?](reload/) We held a POST open
through an nginx reload, let an idle connection close and waited for
the retiring worker to exit. That added about five seconds to each
handover with the default proxy settings.

## What the client could see

[The relay](control.py) primes two live connections with a GET each.
It withholds a different message on each one. Both controls ran on
both revisions of all three servers.

| Attempt | What the relay did | What the client saw | What the probe recorded |
| --- | --- | --- | --- |
| 1 | Sent the POST, checked the whole successful response and withheld it | EOF | ID 1 |
| 2 | Withheld the POST | EOF | Nothing |

Blindly resending both could repeat the first effect. See
[RFC 9110 §9.2.2](https://www.rfc-editor.org/rfc/rfc9110#section-9.2.2).
The probe's effect is an in-memory append before generating the reply.
A crash before the final report leaves the outcome unknown. A real
deployment needs a record at the application's own transaction boundary.

## Continuous traffic during replacement and rollback

The [driver](../run.py) uses 24 loopback clients, one inherited
listener and one serving process at a time. Each run alternates two
builds through ten replacements and ten rollbacks. Clients mix small
GETs, 8 MiB downloads and 9,000-byte POSTs. Every POST gets a unique
number within that run. The probe validates the upload and records
its ID before replying. Duplicates remain visible. The cap is one
million attempts. These probes do not change the server libraries.

| Archive | Attempts | Recorded and answered | No record or reply | First GETs unanswered | Rollout |
| --- | ---: | ---: | ---: | ---: | --- |
| [C#](samples/csharp.jsonl) | 2,200 | 2,102 | 98 | 0 | Pass |
| [C# repeat](samples/csharp-repeat.jsonl) | 4,768 | 4,672 | 96 | 2 | Fail |
| [Blood](samples/blood.jsonl) | 3,212 | 3,115 | 97 | 4 | Fail |
| [Blood repeat](samples/blood-repeat.jsonl) | 4,763 | 4,658 | 105 | 0 | Pass |
| [Native Rattle](samples/rattle.jsonl) | 3,969 | 3,879 | 90 | 1 | Fail |
| [Native Rattle repeat](samples/rattle-repeat.jsonl) | 4,576 | 4,486 | 90 | 0 | Pass |

The driver preserves the original checks, including drain, queued
requests, matching handler totals, response contents and lengths.
The receipt check also fails any lost first reply, including outside
the interval between processes. A later unanswered GET on a reused
socket is counted separately and can still pass. The driver sends
only GET and POST. None of the seven sockets had a POST attempt.

**When were the attempts made?** Of the 576 missing POST replies,
25 attempts began before the supervisor requested stop, 388 between
stop and the exit report, and 163 after the supervisor observed exit
of the process that had served that connection. A client can still
start writing to a socket whose peer has already exited.

For the seven unanswered first requests, the client observed connect
completion 7.5 to 60.8 ms after stop began and before the exit report.
Those are C# repeat connections 121 and 436, Blood 73 and 386–388,
and Rattle 386. The clocks do not say when a process accepted a socket
or whether it dispatched the GET. Trace both events and close alongside
the client write and read before assigning the cause.

**Scope.** The Linux host had a four-CPU quota. The first C# and
Blood runs shared the host with compiler work. The repeats ran
sequentially after those builds. The recorder changes the query string,
does extra validation and takes a lock for each POST. Request totals
depend on scheduling. These runs establish neither comparative speed
nor sustained reliability.

## How to read a run

The first lines give the profile, SHA-256 digests of each executable
(Probe.dll then Http11.dll for C#) and the original driver's failures.
Numbered JSON lines use one-based indices. Swap timings use milliseconds.
Other times use monotonic nanoseconds from the same observer’s start.

| Section | Record |
| --- | --- |
| `rows` | Original swap counters and timings. POST misses are increments. First-request misses are cumulative. |
| `connections` | Client number, observed connect completion, first validated reply time and build. Nulls mean no validated first reply. |
| `attempts` | POST ID is the row number. Values are connection number, time just before writing, outcome time and replying build or null. |
| `processes` | Build, start, stop, observed exit and application IDs from that process. Build labels repeat on rollback. |

[Replay](replay.py) requires exactly one generation of the replying
build consistent with the interval between connect and first reply.
A socket can wait in the queue before a process starts. A missing
first reply supplies no owner. The app reports must contain each
answered ID exactly once, on the right generation. A missing report
cannot establish absence. The [Lean proof](model/) derives the
partition of unanswered IDs under explicit per-ID assumptions.
It assumes accurate lists and leaves clocks, collection and the
application's commit semantics outside the theorem.

## Reproduce

Run from the repository root with full history and the
[project toolchains](../../../scripts/setup-toolchains.sh). The tests
require all three failed archives to keep failing. The last command
below returns nonzero on purpose.

```sh
source env.sh
python -B -m unittest bench.rollout.receipts.test_replay bench.rollout.rattle.test_accounting
lean -DwarningAsError=true bench/rollout/receipts/model/Receipts.lean
python -B -m bench.rollout.receipts.replay bench/rollout/receipts/samples/blood.jsonl
```

Use the [probe at 1c027330](https://github.com/davidfowl/wirelab/tree/1c027330/bench/rollout)
with libraries from [5797e8e3](https://github.com/davidfowl/wirelab/commit/5797e8e3)
and [059bf75c](https://github.com/davidfowl/wirelab/commit/059bf75c).
Build before running traffic. The .NET SDK was 11.0.101 with runtime
11.0.1. Blood was 0.0.19 at 5e13f0cd with store c0ae8ad1.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
work=$(mktemp -d)
bash bench/rollout/receipts/build-dotnet.sh "$work/dotnet"
for rev in 5797e8e3 059bf75c; do
    dir="$work/blood-$rev"
    mkdir -p "$dir/bench/rollout/blood"
    git archive "$rev" src/blood | tar -x -C "$dir"
    cp bench/rollout/blood/*.blood "$dir/bench/rollout/blood/"
    echo 'Workspace { members: ["src/blood", "bench/rollout/blood"] }' > "$dir/workspace.blood"
    (cd "$dir/bench/rollout/blood" && blood build -o rollout)
done
git diff --exit-code 059bf75c -- src/rattle
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :hello)
python -B - "$work" <<'PY'
from pathlib import Path
from bench.rollout.rattle.build import pair
import sys
pair(Path(sys.argv[1]), "5797e8e387f135c3e103f3155a1c16bc045fd0dd")
PY
```

The [native builder](../rattle/build.py) uses current Rattle sources
for the new library. Stop if the diff above is nonempty. The measured
builds reused unchanged helper and standard library outputs, reran
the library proof stages and probe verdict, and checked the published
file against that verdict. The recipe copies the verdict directly.
Compiler SHA-256 was
`f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0`.
Independent clean builds and binary reproducibility remain open.

Run on isolated loopback. Use a fresh output name for every capture.
Capture keeps the completed report when the verdict fails. Repeat
with a different filename to record a second run.

```sh
cs=bench/rollout/csharp/bin/Release/net11.0/Probe.dll
blood=bench/rollout/blood/rollout
for binary in "$work"/dotnet/*/"$cs" "$work"/blood-*/"$blood" "$work"/rollout-{o,n}; do
    python -B -m bench.rollout.receipts.control "$binary"
done
python -B -m bench.rollout.receipts.capture 'C#' "$work/dotnet/5797e8e3/$cs" "$work/dotnet/059bf75c/$cs" "$work/csharp.jsonl"
python -B -m bench.rollout.receipts.capture Blood "$work/blood-5797e8e3/$blood" "$work/blood-059bf75c/$blood" "$work/blood.jsonl"
python -B -m bench.rollout.receipts.capture Rattle "$work/rollout-o" "$work/rollout-n" "$work/rattle.jsonl"
```
