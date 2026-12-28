# Where did the CPU outside the timed GETs go?

[Plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8145901521) · [Recorded launches](trials.jsonl) · [Earlier comparison](../)

**Connection setup and close deserve attention first.** In all six
rounds, each .NET 11 Native AOT build spent more server CPU than nginx
in both intervals. The cached board saved 21.71 µs per connection in
the timed reads relative to nginx but spent 32.18 µs more during setup
and 15.33 µs more during close. Keep the original board. The cached
version still misses the memory requirement.

## How much server CPU did each connection use?

Arithmetic means in µs per connection over 18,000 connections per row.
One connection carries 18 validated GETs. The timed column covers **16**
of those GETs. Rows add up before rounding.

| Server | Setup | First | Timed | Reuse | Close | Rest | Whole |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | 52.16 | 18.11 | 282.94 | 11.92 | 27.07 | 0.44 | 392.63 |
| Cached | 42.06 | 16.33 | 244.26 | 12.51 | 25.70 | 0.55 | 341.40 |
| Original again | 52.45 | 17.28 | 250.33 | 16.38 | 29.13 | 0.30 | 365.87 |
| nginx | 9.87 | 17.97 | 265.97 | 16.72 | 10.37 | 0.00 | 320.89 |

Setup ranged from 39.5 to 86.4 µs on the original and 42.9 to 75.9
on the identical repeat. All boards use the same HTTP library. No
client has requested the task yet at this barrier. The variation makes
it particularly risky to attribute the setup difference to caching.

## How much memory was resident before the first request?

Median process PSS in MiB at each barrier. Ready precedes the seed PUT.
Open precedes the first GET **in that group**. End follows the 16 timed
waves in group three. Empty is at least 250 ms after the final drain.

| Server | Ready | Open 1 | Open 2 | Open 3 | End | Empty |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | 4.37 | 8.05 | 15.14 | 24.60 | 25.60 | 27.15 |
| Cached | 4.56 | 8.19 | 14.04 | 17.55 | 24.82 | 26.20 |
| Original again | 4.38 | 8.08 | 15.14 | 24.70 | 25.58 | 26.64 |
| nginx | 4.65 | 5.19 | 5.20 | 5.20 | 5.22 | 5.01 |

The original board was already at 24.60 MiB when group three connected.
The prior groups still matter. PSS cannot distinguish live objects,
pooled buffers or unused committed pages. It excludes kernel socket
memory. The [original gate](../../../budget26/factors/#what-passed-the-first-comparison)
requires lower final and empty PSS than **both** controls in every
round. In round four the cached board ended at 27.29 MiB against
29.50 and 25.26. Empty PSS was 28.67 against 29.51 and 26.29. Both
checks fail even though the paired medians improved.

## What happened to the deadlines?

All 1,296,000 GETs passed content checks. Each row covers 288,000 timed
GETs. The first two columns show medians for the last group. The last
three count misses across all groups against the original 50 ms budget.

| Server | GET/s | Scheduled p99 ms | Late waves | Late GETs | Late before write |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original | 20,859 | 43.26 | 22 | 20,663 | 14,099 |
| Cached | 20,874 | 26.80 | 8 | 7,697 | 5,102 |
| Original again | 20,896 | 33.81 | 8 | 7,521 | 4,653 |
| nginx | 20,817 | 22.15 | 13 | 12,911 | 9,187 |

No throttling was recorded. In round three the first group's achieved
rates on all boards exceeded nginx by over 6%. The two identical
controls differed by up to 88.4% of their mean on scheduled p99.
Caching also missed the first group's release p50 gate by 3.44%.
These short paced runs cannot establish a speed ranking. The read
returns the same 1 KiB task, length, type and ETag, but nginx serves
a file with sendfile while the board supports edits. We measured only
reads of the seeded revision.

## When do the clocks start and stop?

This uses the [same server binaries and six launch orders](../#accounting)
as the earlier comparison. Each process serves three successive groups
of 1,000 connections. A group has five intervals, observed separately
on every server process including the nginx master and both workers.

| Interval | Begin | End |
| --- | --- | --- |
| Setup | Before starting the driver | All dials complete and the server owns all 1,000 sockets |
| First | Tell driver to send | First GET checked on every socket |
| Timed | Release the paced workload | Last of 16 waves checked |
| Reuse | Request one more GET on each socket | All 1,000 checked |
| Close | Signal driver to exit | Driver exited and server sockets drained, including the PSS check |

The [driver](client.patch) waits at the first barrier. Its virtual-time
test holds back permission until after the dial deadline and checks zero
GETs, then checks the three sweeps without a redial. Linux can finish a
handshake before the application accepts. We wait for descriptors in
the server processes too. The previous run let requests begin during
dialing. This changes the workload, so compare **within** this run.

The intervals measure server CPU while the observer waits for each
milestone. Setup includes waiting for the descriptor check. Application
initialization can continue after accept. The first and last sweeps
use four lanes. The timed waves use 1,000 at 50 ms intervals. Do not
interpret the intervals as function profiles or per-request latencies.
Work between them counts in the remainder. The whole clock starts
after seeding and ends after group three drains, before the quiet wait.

[Replay](report.py) checks the clock order across groups on each process,
the span from initial setup to final drain against each process budget,
and the two existing timed and close counters. [Lean](Ledger.lean) proves
the five charges plus remainder equal total CPU for any list of processes
with no individual overcharge. It also recomputes all 24 launch totals.
That arithmetic assumes complete process membership and accurate clocks.
[Vigil](../../../../../../spec/vigil/pacing.vigil) judges adjacent waves
at the original deadlines. It does not
verify the kernel clocks or identify the cause of a delayed response.
The archive stores elapsed whole CPU per process. It cannot detect a
uniform shift of every timestamp on one clock. The archive pins the
driver digest. A fresh replay compares it to the local driver because
rebuilding Go in a different temporary directory can change that digest.

## Reproduce

Use the [board toolchain](../../#reproduce) on Linux x64. The archived
builds use WireLab at `94f36137` and nginx 1.31.12 at `52f869bc`. Use
CPUs 0 and 1 for the server, CPU 4 for the Go driver with one execution
slot and a shared quota of four CPUs. Run unprivileged with the
repository loopback port lock. The first block replays the archive.

```bash
set -e
source env.sh
d=bench/deployment/footprint/board
m=bench.deployment.footprint.board.nginx.phases
bash scripts/ci/vigil.sh
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
```

For a fresh measurement in the same shell, use the driver with the
additional barrier.

```bash
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=2
out=$(mktemp -d)
git submodule update --init --depth 1 -- comparison/sources/nginx
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$out/ref"
cp "$out/ref/objs/nginx" "$out/nginx"
for app in stock cached; do bash "$d/build.sh" "$out" "$app" ordinary; done
bash "$d/nginx/phases/client.sh" "$out"
taskset -c 0,1 python -B -m "$m.capture" "$out"
python -B -m "$m.report" "$out"
```
