[Server RC10](../) · [Release limits](../../../../bench/soak/origin/#release-limits) · [Earlier misses](../../97696b55/resources/level/)

# Can the private C# origin recover under pressure?

Each run uses the [archived application](../load/dotnet.json) on .NET
11.0.1 JIT. The origin runs alone in a Linux cgroup with four CPUs,
512 MiB, no swap and a 96 MiB GC heap limit. It inherits soft and hard
descriptor limits of 512. Each run starts on a fresh VM. nginx, the
observer and the driver share those CPUs outside the origin group.
That arrangement can show what the origin retained. It cannot qualify
[separate-host throughput](../../../../bench/soak/origin/split/).

## When all slots were occupied

**Both one-second deadlines passed.** The [waiter run](https://github.com/davidfowl/wirelab/actions/runs/52998376867)
went straight to the origin because nginx admits only 56 requests.
All 64 uploads received 100 Continue. The next GET waited in silence
for 250 ms. We then finished one upload.

| [Client observation](waiter.json) | Time |
|---|---:|
| Original upload completed after starting its body | 9.59 ms |
| GET checked after the same trigger | 10.46 ms |
| GET checked from dial, including the hold | 261.13 ms |
| Independent observer saw the GET connection half-close after the trigger | 10.63 ms |

The [observer](waiter.py) times the client action. It cannot timestamp
the server's internal slot release. All 66 exchanges completed, including
the credit query. All 32 MiB were free. The same two socket descriptors
remained before and after the run. The two queue samples bracket the
test and can miss its peak. The earlier [1,431 ms delay](../../../../bench/soak/origin/slots/)
remains unexplained. This run meets the [requested check on RC10](https://github.com/davidfowl/wirelab/issues/4#issuecomment-8221082922).

## Could we reuse all 32 MiB twenty times?

**Yes.** The [ten-minute run](https://github.com/davidfowl/wirelab/actions/runs/52997716847)
started a wave every 30 seconds. Each wave filled the budget with four
fixed-length and four chunked uploads. Each lacked one byte. A ninth
upload received 503 while a GET through nginx succeeded. Resetting one
upload freed exactly 4 MiB. Its replacement used that credit. We sent
all eight final bytes, checked eight checksums, made another GET and
observed all credit back with an empty queue.

| [Recorded observations](waves.json.gz) | RC10 | Limit |
|---|---:|---:|
| Recovery from the final bytes, median and worst | 41.23 and 45.50 ms | 5,000 ms |
| Peak process RSS | 158.37 MiB | 176 MiB |
| Peak cgroup charge | 129.61 MiB | 384 MiB |
| Quiet RSS growth between half-run maxima | 0.89% | 10% |
| Maximum observed open descriptors | 60 | 448 |
| Maximum observed accept queue | 1 | 56 |
| Longest interval spanning adjacent queue readings | 524.45 ms | 1,000 ms |

Process RSS can include pages charged to other groups. Keep both
measurements. Maximum quiet RSS went from 153.71 to 155.09 MiB. The
first quiet sample had 18 threads. The remaining 19 samples had 19.
The same two socket descriptors and inodes remained at every quiet
sample. No forced collection ran. The 1,492 queue readings showed no
listen drops or overflows. All 160 uploads, 40 proxied GETs and 132
credit queries completed. The host counted 20 overloads and 20 transport
failures from the deliberate refusals and resets, then drained.

The [shorter RC8 waves](../../97696b55/resources/level/) failed the
thread check and once saw a third socket. RC10 passed at the planned
cadence. The builds, machine and idle intervals differ, so this cannot
isolate which change mattered.

Codex reviewer `review24` independently matched the [archive hashes](archives.csv)
and [waiter](waiter-machine.txt) and [wave](recovery-machine.txt) machine records,
then recomputed both results. The compressed wave record expands to the
exact bytes from the original ZIP.

## How to repeat

On 31 December 2026 we used the [manual workflow](../../../../.github/workflows/origin-recovery.yml)
on GitHub's Ubuntu 24.04 runners. It checks the archived load ZIP,
rebuilds nginx from the pinned source and checks its executable digest.
Every job creates a fresh network namespace with loopback only.

```sh
revision=b9923a213f3c5b19a75e137ca252a088fd195573
gh workflow run origin-recovery.yml --ref main -f revision="$revision" -f workload=waiter
gh workflow run origin-recovery.yml --ref main -f revision="$revision" -f workload=recovery
```

To replay both records from the repository root without a server,
run the following command. The [negative controls](test_waiter.py)
reject a miss on either clock, even with a timely half-close.

```sh
python3 -B - <<'PY'
from evidence.server_build.b9923a21.resources import waiter
from pathlib import Path
from importlib import import_module
import gzip, json
root = Path(waiter.__file__).parent
waiter.validate(json.loads((root / "waiter.json").read_bytes()))
repeat = import_module("evidence.server_build.97696b55.resources.level.repeat")
repeat.validate(json.loads(gzip.decompress((root / "waves.json.gz").read_bytes())), isolated=True)
PY
```
