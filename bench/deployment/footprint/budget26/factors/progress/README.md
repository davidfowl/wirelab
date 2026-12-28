# Did the server pause before the deadline?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8142902962) ·
[Ordinary measurements](../#did-the-apparent-improvement-repeat) ·
[Diagnostic runs](trials.jsonl)

**No recorded GC suspension overlapped the first 50 ms of any of the
12 waves that started a run of misses.** One initially looked like a
match. In the first candidate process, group 1, wave 11, the first
overlapping suspension began at least **35.548 ms after** the deadline.
It could have delayed completion. The wave was already late.

The [ordinary confirmation](../confirm.jsonl) still stands. With 1,000
senders the candidate used 34.17% less final open PSS but timed server CPU
rose 4.50% and scheduled p99 rose 22.33%. Keep the shipping defaults.
The diagnostic builds add timestamp writes, a 54,000-element array and a
trace collector sharing the server CPUs. They cannot rank the builds or
explain the earlier runs retrospectively.

## What happened at 50 ms?

Each wave releases 1,000 GETs. The next wave waits for every checked
reply, even if its scheduled time has passed. A single long stall can
therefore produce thousands of late GETs before a sender can write.

| Process | Late waves out of 288 | Late GETs out of 288,000 | Write not started | Started, awaiting entry | Entered, awaiting reply check |
| --- | ---: | ---: | ---: | ---: | ---: |
| Stock | 19 | 17,882 | 14,384 | 406–431 | 3,067–3,092 |
| Candidate | 20 | 19,290 | 16,256 | 568–583 | 2,451–2,466 |

Of the 16,256 candidate GETs still waiting to write, **12,000** belonged
to waves whose release came after the deadline. For the six initial
misses alone, 3,598 of 5,971 late GETs had yet to start writing, even
though all six waves had been released. Server work, socket delivery
and client scheduling can all affect when a reply gets checked.

| Process and wave | Waves | GC overlap from target to deadline | Target to last check | Actual release to last check |
| --- | ---: | ---: | ---: | ---: |
| Stock, first miss | 6 | 0 | 0 | 0 |
| Stock, inherited miss | 13 | 0 | 0 | 0 |
| Candidate, first miss | 6 | 0 | 1 | 1 |
| Candidate, inherited miss | 14 | 6 | 6 | 1 |

An inherited miss follows a wave that finished after this wave's release
target. In all three columns every overlap decision was the same for
every allowed clock offset. On-time waves also overlapped suspensions
during active work, 10 for stock and 40 for the candidate. None of
these counts identifies a cause. The next useful measurement is
elapsed versus running time for the sender and server threads around
the **first** miss, retaining both the scheduled and actual release.

## How to read the bounds

The [capture](capture.py) uses one EventPipe trace across three groups.
Each fresh Go process gets its own origin bracket between the parent's
go signal and the observed finish less the client's elapsed time.
[Sorted write starts, handler entries and reply checks](../../../residency/progress/)
narrow that bracket across all 16 waves of the group. The widest remaining
uncertainty was 1.295 ms rounded up. The last entry and last reply can
belong to different clients.

For N GETs, W write starts, E entries and C checked replies at the same
deadline, the three columns count N − W, W − E and E − C.
[Lean](Partition.lean) proves that their sum is N − C given
C ≤ E ≤ W ≤ N. If E is between L and H, combine the high estimate for
one pending stage with the low estimate for the other. Adding both
maxima would overcount by H − L. For stock, 14,384 + 406 + 3,092
and 14,384 + 431 + 3,067 both give 17,882.

[Replay](report.py) checks all 576 waves against Lean for pacing,
entry classification and counts, and 1,717 individual suspension
comparisons for overlap. Vigil judges 540 adjacent wave pairs and
1,152 earliest/latest entry traces. A match includes an expected
deadline violation. The checks assume correct instrumentation, barrier
membership and clock rates. Aggregates cannot reconstruct individual
ranks. [EventPipe controls](../../../residency/pauses/) check event loss,
collection counts and two forced collections only after the last drain.
A suspension interval includes runtime coordination and excludes
concurrent GC work outside that interval.

## Reproduce

Linux x64, .NET SDK 11.0.101, runtime 11.0.1, dotnet-trace 11.0.756701,
Go 1.27.5 and Lean 4.19.0. See the [parent prerequisites](../#reproduce).
Start at the repository root. The first block needs no live server.

```bash
set -e
source env.sh
m=bench.deployment.footprint.budget26.factors.progress
bash scripts/ci/vigil.sh
python -B -m unittest "$m.test_report"
python -B -m "$m.report"
```

Six pairs alternate order. Stock and [library2](../#how-we-separated-the-changes)
share the store application. The latter uses the first-read and writer
changes with a 2 MiB Gen 0 maximum budget. Each server seeds a 1 KiB
body once. Each group opens 1,000 sockets, warms each, runs 16 timed
waves, checks every socket again and drains to zero. All 576,000 timed
and 72,000 other GETs passed reply checks. No cgroup throttling was
recorded. Use five available CPUs and a fresh private output directory.
Here the network namespace launcher was unavailable, so we used the
loopback port lock on 28739.

```bash
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
d=bench/deployment/footprint
out=$(mktemp -d)
bash "$d/first_fill/writer/growth/client.sh" "$out"
dotnet build "$d/residency/pauses/Reader/Reader.csproj" -c Release --disable-build-servers -o "$out/reader"
bash "$d/budget26/factors/progress/build.sh" "$out"
taskset -c 0-3 python -B -m "$m.capture" "$out"
python -B -m "$m.report" "$out"
```

The archived client and trace reader match their previous hashes.
Fresh builds can embed different paths, which replay reports. Both
HTTP library inputs must match the ordinary runs. The two managed
diagnostic hosts must match each other. Keep raw traces local.
