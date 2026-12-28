# How many clients actually spent a second dialing?

[Plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8146866452) · [Recorded intervals](trials.jsonl) · [Replay](report.py)

**100 of 36,000 calls** at backlog 128 took over one second. But
6,377 calls had yet to *start* one second into their group. The
four dial workers were all busy in every group with pending calls
at that instant. At 1,024 every dial finished within the first second.

In one group 641 calls were done, four were active and 355 had yet to
start. Treating those 359 unfinished calls as slow handshakes would
misidentify where most of the clients waited.

## Where were the 1,000 clients at one second?

Totals over 18 groups per row. The first three counts partition the
clients. The last count measures individual duration over the whole
run, so it can include calls that began after the one-second mark.

| Backlog | Pending | Active | Done | Calls over 1 s |
| --- | ---: | ---: | ---: | ---: |
| 128 | 3,049 | 49 | 14,902 | 49 |
| 1,024 | 0 | 0 | 18,000 | 0 |
| 128 again | 3,328 | 47 | 14,625 | 51 |

The larger backlog shortened total dial time in all six batches,
by a median 89.03% against the mean of both controls. Setup CPU
fell 19.23% by the same calculation, beating both in four batches.
All 54 groups had permission before three seconds. The driver
released warmup 0.124 to 15.713 ms after the target.

## Did that improve HTTP?

All 972,000 responses passed the content checks. Each row has 288,000
paced GETs with a 50 ms deadline. PSS, server CPU and scheduled p99
are medians of the last group across six launches. No quota throttling
was recorded.

| Backlog | Late waves / 288 | Late GETs | Late before write | PSS | CPU/GET | p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 128 | 20 | 16,199 | 9,852 | 25.92 MiB | 18.82 µs | 35.74 ms |
| 1,024 | 11 | 8,482 | 5,419 | 29.81 MiB | 18.59 µs | 60.29 ms |
| 128 again | 0 | 0 | 0 | 26.07 MiB | 17.21 µs | 27.27 ms |

**Keep the default.** The identical controls bracket the larger
queue's late-wave count. The [original gates](../#what-happened-once-the-sockets-were-open)
still fail. Comparing within batches before taking medians, the
larger queue used 2.27% less timed CPU in the final group but
15.24% more PSS and 13.34% higher scheduled p99. The controls
themselves differed by up to 177.46% of their mean on that latency.
We have evidence of faster setup on this host. The HTTP results
cannot support a ranking.

## What changed in this run?

The [earlier comparison](../) sent the first GET as soon as the
supervisor allowed it. Here each group starts a fresh Go clock before
dialing. Four workers open 1,000 sockets. The supervisor observes the
server holding all 1,000, samples memory and sends permission. The
driver releases the warmup loop at or after the later of two instants,
permission and three seconds from dial start. Three seconds exceeds
the previous maximum dial wave of 2.164 s. This is a local benchmark
choice. A late permission still delays the group.

The [patch](client.patch) records both endpoints of every dial and
the permit and release offsets. All use that one monotonic clock.
Release precedes the warmup loop. It cannot tell us when the kernel
or server saw the first byte. The supervisor's first phase includes
the wait and reading the offsets. The 16 paced waves begin on a fresh
barrier after warmup. The earlier driver did less measurement work,
so a difference between runs cannot isolate the effect of the wait.

We reused the same [Native AOT task board](../../../) and the
same [six launch orders, kernel backlog check and sockets](../#reproduce).
No change to the server. Memory is server process PSS, excluding kernel
queues. Client dial durations include scheduling. Neither the TCP
handshake cost nor a retransmission count can be inferred from them.

## What do the checks establish?

- [Vigil](../../../../../../../spec/vigil/dial_release.vigil) checks
  the order and count of the release marks. The target is calculated.
  The other times come from the driver. A wrong clock origin, ignoring
  permission and ignoring the target each have a failing scenario.
  A late wakeup is legal and stays in the record.
- [Lean](Dials.lean) proves that every valid interval belongs to exactly
  one of three sets at a given instant. A dial finishing then is done.
  One starting then and finishing later is active. A later start is
  pending. An individual dial over a second implies a wave over a second.
  Two consecutive one-second dials disprove the converse.
- When all lanes are busy, Lean proves that a later positive-duration
  dial cannot start until at least one of those lanes is free. The
  [replay](report.py) checks the four-lane bound by sweeping the recorded
  intervals and compares all three counts and the slow count with Lean.
  Both checks trust that the driver recorded its calls faithfully.

## Reproduce

From the repository root on Linux x64 with the [board toolchain](../../../#reproduce),
run the archive checks first. The live run needs the same affinity,
quota and exclusive loopback port as the parent comparison.

```bash
set -e
source env.sh
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=2
d=bench/deployment/footprint/board/park/backlog
m=bench.deployment.footprint.board.park.backlog.release
bash scripts/ci/vigil.sh
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
out=$(mktemp -d)
bash "$d/build.sh" "$out"
bash "$d/release/client.sh" "$out"
taskset -c 0,1 python -B -m "$m.capture" "$out"
python -B -m "$m.report" "$out"
```
