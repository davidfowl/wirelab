# Does the driver change the task board result?

[Plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8145223795) · [Raw runs](trials.jsonl) · [Original experiment](../)

**The memory saving repeated. The latency verdict changed with the
driver.** The cached board used about 40% less proportional resident
memory after two rounds of connection replacement. With one CPU for the
driver it passed all the final checks. With two CPUs it failed at least
one latency check at both Go settings. We left the sample unchanged.

## What changed with the driver?

Each row includes all three builds, six rounds per build, 864 waves and
864,000 timed GETs. A first miss starts a run of late waves. A continued
miss immediately follows another miss. Unreleased GETs count toward the
late total.

| Driver | First misses | Continued | Late GETs | Still waiting for release |
| --- | ---: | ---: | ---: | ---: |
| one | 14 | 11 | 22,908 | 8,000 |
| wide | 7 | 10 | 15,960 | 8,000 |
| two | 11 | 5 | 12,287 | 3,000 |

Holding CPU placement fixed and going from one Go slot to two cut
the number of late GETs but **increased** the number of first misses.
Compare the same build and round across those two modes. Across 18
pairs, median final-group server CPU per GET rose 12.60% and driver CPU
rose 12.04%. Median paired scheduled p99 fell 11.64%. A driver change
alone can affect CPU on both ends. A deadline miss does not identify
which end caused it.

## Did caching pass?

Each row compares caching with two original runs in the same driver
mode. PSS excludes kernel sockets. Open PSS is sampled with 1,000
connections, empty PSS at least 250 ms after the final drain. Release
latency starts when the driver releases a wave. Scheduled latency starts
at the original target even if the previous wave is still running.

| Driver | Open PSS | Empty PSS | Whole server CPU/GET | Release p50 | Release p99 | Scheduled p99 | Result |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| one | −40.20% | −38.05% | −4.69% | −15.39% | −15.31% | −15.52% | Pass |
| wide | −41.38% | −40.55% | −0.75% | **+0.42%** | **+17.99%** | **+39.34%** | Fail |
| two | −39.42% | −37.80% | −6.55% | **+1.32%** | −8.26% | −6.89% | Fail |

The cached board beat both controls on PSS in all 54 open groups and
all 18 drained comparisons. The wide driver also missed write-to-check
p99 by 15.66%. Final-group CPU and GET/s passed in all modes. In the
second group the one-CPU driver missed the rate and all four latency
checks. The largest difference between
identical controls on scheduled p99 was 104.81% of their mean. The
results give no reliable speed ranking. Even the passing mode had
10,043 late cached GETs across all groups. Of those, 6,429 had yet to
start writing, two were writing and 3,612 were awaiting a checked reply.

All 2,916,000 GETs passed the response checks, including 2,592,000 timed
GETs. No group recorded quota throttling. Lean replayed 2,592 wave
decisions, 162 miss counts and 18 paired CPU and memory decisions.
[Vigil](../../../../../vigil/models/pacing.vigil) judged 2,430 pairs
of consecutive waves. This checks that the driver retained its targets
and waited for completion. The missed deadlines remain in the results.

## What did we hold fixed?

On the previous four-CPU server the cached board used about 39% less
resident memory, but p99 from scheduled time rose 48.45% at 1,000
senders. Driver and server together could use five CPUs against four
CPUs of shared quota. This follow-up keeps their combined CPU sets
within that quota. The server now runs on CPUs 0–1 with two .NET
processors. This can change GC and server scheduling. Compare drivers
**within** this run. The original failure still counts.

| Driver | Allowed CPUs | Go execution slots |
| --- | --- | ---: |
| one | 4 | 1 |
| wide | 3–4 | 1 |
| two | 3–4 | 2 |

The runner checks affinity before and after each timed group and sets
`GOMAXPROCS` at launch. It does not read that value back from the Go
runtime. The three modes share one cgroup with other work on the machine.
Disjoint CPU masks do not guarantee exclusive CPU time.

The binaries match the previous run byte for byte. The original and
repeat are the same executable started separately. The cached variant
builds two responses at PUT and scans request headers by index. Every
process serves a single 1 KiB revision. Each of three groups opens 1,000
sockets, warms each once, sends 16 waves at 50 ms intervals with one
sender per socket and checks reuse before draining. The driver validates
status, fields and every byte. The server and driver CPU clocks span the
same timed requests. Whole server CPU includes setup and teardown of the
three groups after the seed PUT.

All six orders of the three builds run once. For each build we also use
all six orders of the three driver modes. The
[original gates](../../budget26/factors/#what-passed-the-first-comparison)
apply independently to each mode. Open and drained PSS must beat both
original runs in every round. For other metrics compare the cached build
to the mean of its two controls within a round and take the median of
those six changes. CPU and latency may not rise and rate may not fall.

## Which side of the deadline?

Suppose the driver releases a wave at 49,999,999 ns and starts a write
at 50,000,000 ns. If the write returns one nanosecond later, the request
is **writing** at the deadline. Move the cutoff one nanosecond earlier
and it looks like the driver has yet to start. A [negative control](test_report.py)
makes that mistake in the caller while leaving its classifier intact.

[Lean](Deadline.lean) proves for every ordered set of four client marks
that the first missing event gives the same classification as counting
how many marks are at or before the deadline. The marks are release,
write start, write return and checked reply. Fewer than two means the
write has yet to start. Fewer than four means the GET is late.

The [report](report.py) compares the Python classifier to the independent
Lean count on all 48 relative orderings, including ties. It also moves each
case to each of the 16 planned boundaries and runs the progress recorder.
These
vectors cover comparisons of the ordered marks. They cannot prove Python
execution correct for arbitrary arithmetic, establish server arrival
times or reconstruct individual GETs from archived group summaries.

## Reproduce

On Linux x64 with four CPUs of cgroup v2 quota and CPUs 0–4 available,
use the [previous build instructions](../#reproduce) through the client
build. Reuse that output directory as `out`. The archive replay needs
Lean and Vigil and uses no sockets. Fresh runs check local binary hashes
against the new recording. Leave `trials.jsonl` absent in the output
directory before capture. These runs used the loopback port lock.

```bash
set -e
source env.sh
m=bench.deployment.footprint.board
bash scripts/ci/vigil.sh
python -B -m "$m.cpus.report"
python -B -m unittest "$m.cpus.test_report"

export DOTNET_PROCESSOR_COUNT=2
taskset -c 0,1 python -B -m "$m.check" "$out"
taskset -c 0,1 python -B -m "$m.cpus.capture" "$out"
python -B -m "$m.cpus.report" "$out"
```
