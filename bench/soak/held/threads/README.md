# Which .NET threads remained after the upload batches?

[Issue #327](https://github.com/davidfowl/wirelab/issues/327) ·
[Original workload](../) · [Capture](capture.py) · [Replay](replay.py) · [Records](runs/)

The first [matched comparison](../runs/periods.csv) counted 22, 26, 27
threads in C# start 5 and 22, 23, 27 in start 6. Both were chunked.
The allowance was 26. Those records have no thread identities.
This follow-up uses the same application and library digest.

**Seven of eight processes exceeded the first quiet count plus four.**
Six crossed the limit in the first batch and remained above it at all
three repeat observations. Start 6 crossed in the second batch.
Start 0 finished exactly at the limit. All 48 pairs of scans matched
the corresponding process counts.

| Start | Full bodies | Thread limit | Total in periods 1–3 | Total in periods 4–6 | Pool change | GC change |
|---|---|---:|---|---|---:|---:|
| 0 | Fixed | 25 | 21, 22, 24 | 24, 25, 25 | +2 | +2 |
| 1 | Chunked | 26 | 22, 28, 28 | 28, 28, 28 | +5 | +1 |
| 2 | Chunked | 26 | 22, 25, 27 | 28, 28, 28 | +5 | +1 |
| 3 | Fixed | 25 | 21, 26, 29 | 29, 29, 30 | +7 | +2 |
| 4 | Fixed | 25 | 21, 22, 29 | 29, 29, 29 | +6 | +2 |
| 5 | Chunked | 25 | 21, 23, 28 | 28, 28, 28 | +5 | +2 |
| 6 | Chunked | 25 | 21, 24, 24 | 26, 28, 28 | +5 | +2 |
| 7 | Fixed | 26 | 22, 23, 28 | 28, 28, 28 | +5 | +1 |

The final two columns compare periods 1 and 6. Across the eight
processes the net increase was **40 pool workers and 13 GC threads**.
Each sample also had one main thread, one socket thread, one JIT
thread, seven other runtime threads and zero unclassified threads.
Across 40 transitions, no previously recorded identity disappeared or
changed role. Both framings missed the allowance. These measurements
cannot establish whether a longer idle interval would reverse the rise.

## Why keep the first baseline?

Resetting the thread allowance at period 4 would hide every repeat
miss. In start 1 the count was already 28 by the second observation.
All five later observations exceeded the original limit of 26.

The memory threshold also depends on where the comparison starts.
We kept the 10% limit for each view of [quiet RSS](runs/periods.csv).

| Quiet RSS compared | Starts over 10% growth |
|---|---:|
| Maximum of periods 2–3 against period 1 | 7/8 |
| Maximum of periods 5–6 against period 4 | 1/8 |
| Maximum of periods 4–6 against maximum of periods 1–3 | 2/8 |
| Maximum of periods 2–6 against period 1 | 8/8 |

The six-period soak uses the third comparison. The capture also
retains both three-period checks and the first baseline throughout.
Status 1 preserves the failures. No start exceeded the peak allowance.
All 5,184 counted replies passed and each period returned the full
32 MiB. The slowest of 2,880 steady GETs took 518.64 ms from write
entry. Lean checked all 144 waves against the six-pause rule. The
thread labels and sample times are outside that proof.

## How to read the evidence

Each process ran two batches of three periods without restarting.
Each period opened 29 connections and ran three waves of six paused
uploads and twenty steady GETs. Repetition preserves counts, payload
patterns and credit checks. The marker includes the wave number, so
two-digit waves add one byte. The second batch inherits the warmed
process. No collection was requested.

The [soak driver](../../run.py) counts threads during its quiet polls
after all connections close. We bracket each call to `holding` with
[Linux task scans](../../../csharp/cpu/threads.py) and retain the two
scans around the final count in each period. The credit check after
that count still runs before the quiet memory reading. Scanning adds
work outside the active period and can change how many times the quiet
loop polls.

Each [task row](runs/tasks.csv) stores a process-local ordinal for the
combination of process ID, thread ID and Linux start tick. The before
and after lists have side 0 and 1 respectively. A stable pair must
have identical identities and names, and its size must equal the OS
thread count. An unstable pair keeps that count with every role unknown.
A thread that lives wholly between samples can escape both scans.

| Code | Role | Observation |
|---|---|---|
| 0 | Application main | Process leader |
| 1 | Pool | `.NET TP Worker` |
| 2 | Sockets | `.NET Sockets` |
| 3 | JIT | `.NET Tiered JIT` |
| 4 | GC | `.NET Server GC` or `.NET BGC` |
| 5 | Other runtime | Other names beginning with `.NET ` |
| 6 | Unknown | Remaining tasks |

These are thread labels. The [application](../../csharp/Program.cs)
uses a pool task to wait for shutdown on standard input. Pool workers
can also execute handlers. The labels do not establish task ownership,
how busy threads were, why the runtime added them or how long they
would live after a longer pause.

## Reproduce on Linux

From the repository root, use SDK 11.0.101 and the public adapter
from 6e075a16. The recorded capture shared a four-CPU quota. Each
framing ran four times, alternating the first framing in each pair.
The 96 MiB .NET heap limit and 176 MiB peak allowance remain unchanged.
There was no requested collection or thread-pool tuning.

```bash
source env.sh
dotnet build bench/soak/csharp -c Release --disable-build-servers
out=$(mktemp -d)
taskset -c 0-4 unshare --user --map-root-user --net python tools/netns.py \
    python -B -m bench.soak.held.threads.capture "$out/runs"
# Preserve the exit code. Replay also checks runs that miss limits.
python -B -m bench.soak.held.threads.replay "$out/runs" --lean
python -B -m bench.soak.held.threads.replay --lean
python -B -m unittest bench.soak.held.threads.test_threads bench.soak.held.test_held
```

The checks cover the original and repeated coordinates, timing
windows, task identities, ambiguous scans and growth boundaries.
Reviewer `progress_review` independently recomputed the counts and
role changes from the archived records. In a separate checkout at
87daf84a, moving a scan to 1 ms after the last wave still passed.
Seven polls each sleep 300 ms before counting threads. The regression
now requires enough elapsed time for every reported wait. This is a
lower bound because probes and earlier scans also take time.
