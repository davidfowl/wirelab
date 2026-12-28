# What does suspending inside a field cost?

**When a read suspended inside Host, step allocated 419.375 more bytes
per GET than stock.** Waiting only for the first fragment saved 4.625 bytes.
An inline read showed neither effect. All 4,718,592 measured GETs passed.

| Suspended reads | Stock B/GET | Step B/GET | Stock / step / repeat median process CPU ns/GET |
| --- | ---: | ---: | ---: |
| Neither | 289.250 | 289.250 | 1,102 / 1,122 / 1,057 |
| First | 404.125 | 399.500 | 1,387 / 1,409 / 1,425 |
| Inside Host | 580.125 | 999.500 | 1,590 / 1,736 / 1,574 |
| Both | 684.125 | 1,103.500 | 1,800 / 1,862 / 1,832 |

Each allocation count held in all six rounds. Repeat matched stock.
The table divides allocated bytes by 65,536 GETs per row before rounding.
The replay prints two decimal places. CPU varied more. Step exceeded both
controls in four of six rounds for each mode that suspended inside Host.
With both reads pending, stock ranged from 1.65 to 2.80 µs/GET.
These observations do not identify the objects behind the allocations.

## Workload

We reuse the [split Host probe](../../../first_fill/writer/reconnect/frames/fragment/)
and its request, reply, suspension and exchange outcome checks on builds
from [90329ad4](https://github.com/davidfowl/wirelab/commit/90329ad4). Each
connection serves 64 GETs. Both reads can finish immediately, the first
can suspend, the second can suspend inside Host, or both can suspend.
The final reply closes the connection, so no idle EOF is measured.

Each of the six orders launches stock, [step](../edit.py) and a copy of
stock once each in fresh Release processes. JIT tiering is off. Every
launch runs the four modes in the same order with 128 warmup connections
and 1,024 measured connections per mode. Allocations cover the driver
thread, including the continuations. CPU covers the process, including
the driver. These are controlled streams. Socket latency and retained
memory need separate measurements.

## Replay

From the repository root, replay the [rows](trials.csv) and check the
[recorded DLL hashes](builds.sha256). The live capture rehashes both
DLLs in every arm before and after the run. Replay checks the manifest
and measured counts. It cannot reconstruct the binaries or replies.

```bash
source env.sh
m=bench.deployment.footprint.idle.session.fragment.run
python -B -m "$m" report bench/deployment/footprint/idle/session/fragment

# Fresh comparison on a quiet host
set -e
export DOTNET_PROCESSOR_COUNT=4
w=$(mktemp -d)
python -B -m "$m" build "$w"
taskset -c 0-3 python -B -m "$m" capture "$w" > "$w/trials.csv"
python -B -m "$m" report "$w"
```
