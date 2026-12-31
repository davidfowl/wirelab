[RC8](../) · [Resource gate #4](https://github.com/davidfowl/wirelab/issues/4) · [Recorded samples](dotnet.json)

# Can another client make progress with 32 MiB of uploads held?

**Yes, in this C# test.** Four fixed and four chunked POSTs each lacked
only their last content byte. A ninth POST asking for one byte received
503 and EOF before Continue. A GET through nginx succeeded while all eight
uploads were still waiting. Resetting one chunked client released exactly
4 MiB. A replacement took that credit. All eight final checksums matched.

| Observation | Free MiB | Active TCP peers | Socket descriptors | All descriptors | RSS MiB |
|---|---:|---:|---:|---:|---:|
| Ready | 32 | 0 | 2 | 51 | 36.48 |
| Eight bodies held | 0 | 8 | 10 | 59 | 70.46 |
| Refusal and GET complete | 0 | 8 | 10 | 59 | 70.64 |
| One client reset | 4 | 7 | 9 | 58 | 70.69 |
| Replacement held | 0 | 8 | 10 | 59 | 70.94 |
| Fresh GET and credit check complete | 32 | 0 | 2 | 51 | 83.29 |

From sending the final bytes to observing recovery took 95.41 ms.
That interval includes a fresh GET through nginx. Both GETs logged one
upstream attempt each. The origin counted 16 completions including six
credit queries, one overload and one transport failure. It drained.

The [driver](check.py) connects directly for uploads and credit queries.
It waits for empty client send and origin receive queues on the held
connections. A client-side write alone could leave most of the data in
transit. The samples also require zero queued accepts and zero origin
send bytes. These observations are taken in sequence, without forcing
collection. RSS stayed **46.80 MiB above startup** after credit returned.
The [sum handler](../../../../bench/soak/csharp/Program.cs) keeps no bodies
after returning. The samples cannot attribute resident pages to live
objects, the pool or the collector.

## What does this settle?

The [small multi-host test](../limits/dotnet.json) checks shared credit
and queued ownership. The [64-slot test](../profile/dotnet-left.json)
checks a waiter after one release. [Refusal counters](../outcomes/refusals-dotnet.json)
distinguish a full proxy from a full origin. This wave adds actual payload
pressure and reuse of a cancelled reservation at the full body budget.
[Lean](../../../../lean/BodyBudget.lean) assumes atomic charges and matching
releases. This test samples one order of those operations.

Keep #4 open. The earlier [1,431 ms waiter](../../../../bench/soak/origin/slots/)
and sustained reclamation under the [deployment limits](../../../../bench/soak/origin/#release-limits)
still need review. These six observations cannot establish a bound on
kernel memory, quiet RSS growth, live allocations or thread recovery.

[Twenty waves on one process](level/) returned all credit each time.
Quiet RSS grew 4.15% between half-run peaks. The thread limit failed
in five windows. A second process retired seven of eight pool workers
during an uninterrupted idle period. It also missed one socket check.

The [separate application measurement](observed/) found 58 queued
accepts against the limit of 56 on a shared host. It includes a
managed allocation counter and a replayable record.

## Repeat on Linux

On 31 December 2026 we used the left [RC8 load build](../load/dotnet.json),
.NET 11.0.1, two shared CPUs and nginx 1.31.12 with the [paced template](../../../../bench/soak/origin/paced.conf.in).
The [memory plan](../../../../spec/CONNECTIONS.md#how-much-memory-does-a-server-need)
sets the managed heap limit to 96 MiB (`0x6000000`) for 64 slots and
32 MiB of credit. The RSS ceiling is 176 MiB. The driver caps the origin
at 512 descriptors after startup. Use the [recorded ZIP](../archives.csv)
and [nginx binary](../interop/SHA256SUMS). Set `archive`, `nginx` and a
fresh `output` path before running.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
python3 -B tools/netns.py taskset -c 3,4 python3 -B -m evidence.server_build.97696b55.resources.check \
  --nginx "$nginx" --archive "$archive" --records evidence/server_build/97696b55 \
  --revision 97696b5577fd0298012d3521e4e7ba100a55830c --output "$output"
```

Two earlier observer versions timed out. The first opened another credit
connection on each socket poll and could not observe startup idle after
318 queries. The second waited for eight peers while keeping the refused
client half-open. The final driver stops querying once credit matches and
closes the refused client after EOF. The server build and timeout stayed
the same.

To check the saved counters offline, run the following from the repository
root. The controls change one observation at a time. This cannot replay
live bytes or establish which actor closed first.

```sh
python3 -B - <<'PY'
from copy import deepcopy
from importlib import import_module
import json
from pathlib import Path

check = import_module("evidence.server_build.97696b55.resources.check")
row = json.loads(Path(check.__file__).with_name("dotnet.json").read_text())
check.validate(row)
for i, key, value in [(1, "free", 1), (2, "active", 7), (3, "free", 0),
                      (4, "fds", 513), (5, "pending_bytes", 1), (5, "queued", 1),
                      (5, "sockets", 3), (5, "hwm_kib", 176 * 1024 + 1)]:
    altered = deepcopy(row)
    altered["samples"][i][key] = value
    try:
        check.validate(altered)
    except ValueError:
        continue
    raise AssertionError((i, key))
print("Saved sample passed and all eight altered samples failed")
PY
```
