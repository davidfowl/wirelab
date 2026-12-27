# Can the same shutdown error hide two different write results?

Yes, for writer 3. In [reverse trial 12](two.jsonl) and
[offset control 1](offset.jsonl), the client read all 16 MiB, saw EOF,
then read `interrupted 1` while expecting `written 3`. One application
write was cancelled. The other succeeded.

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) asks about
**writer 2**. All 17 loaded stops received `written 2` first. Four got
it late. Neither build episode explains the original failure.

## Follow the clocks

Times in ms from the client's stop request. Each row has its own origin.
The server arms its timer later. The portable test gives both resumed
readers a **shared 1,000 ms**, including the wait to see the reports.

| Observation | Reverse 12 under load | Offset 1 without builds |
| --- | ---: | ---: |
| Server armed grace | 283.72 | 354.89 |
| Client observed written 2 | 755.81 | 410.49 |
| Writer 3 resumed after transport write | 1,453.72 | 1,306.93 |
| Final check returned | 1,454.12 | 1,307.52 |
| Cancellation callback | 1,307.54 | 1,476.03 |
| Cancelled at check | Yes | No |
| First unexpected report observed | 1,678.41 | 1,597.04 |
| Recovered report | interrupted 3 | written 3 |
| Stop report observed | 1,997.86 | 1,610.05 |

The reversed trial recovered the last report with just 2.14 ms left in
the 2,000 ms allowance. The whole trial took 2,543 ms from the stop
request. Recovery establishes report order only. It earns no restart
credit and gives the readers no extra time.

The earlier decoder expected a successful writer 3 after this error.
Replay now checks both possible tails, keeps either a failure and
rejects duplicate writer identities. The diagnostic path checks raw
time against the cutoff. A portable result rounded to 2,000.0 ms alone
cannot distinguish events within about 50 microseconds of that cutoff.

## How often did shutdown finish?

The [plan](https://github.com/davidfowl/wirelab/issues/235#issuecomment-8124930463)
varied the priority of the whole listener on Linux. The reader, listener
and two real compiler jobs shared CPU 0. The reader and compiler leaders
stayed at nice 0. Each [forward](one.jsonl) group rotates 0, 6, 9 by one
place. The [second episode](two.jsonl) reverses the sequence. No forced
wait was added to either loaded episode.

| Requested listener nice | Passed / attempts | Other outcomes |
| --- | ---: | --- |
| 0 | 6/6 | None |
| +6 | 3/6 | Two short third bodies, one unexpected third report |
| +9 | 1/6 | Two late, two short third bodies, one readiness timeout |

**10/18 attempts passed, 10/17 actual stops.** Reverse 7 missed the
8 s readiness limit. No placement sample or stop was available. Four
short reads lacked complete server diagnostics. Three already had a
late first report. We cannot assign those four writes a task result.

In forward 7 the server armed at 116.79 ms. The final check passed
at 1,014.13 ms, within a second of arming. The client observed the
report at 1,035.25 ms and correctly failed. In forward 9 the first
report alone took 1,065.78 ms. Replay prints client runnable wait
during each read separately from server checks and report receipt.

All 16 before/after controls passed. Each block ran the ordinary host
at nice 0 and the diagnostic host at all three priorities. Only the
diagnostic host ran during builds. The listener priority affects
startup, timer callbacks and restart too. The thread snapshot at the
last pause cannot identify all future workers. Both builds completed in
each episode and both CPU counters advanced over every resumed read.
Counters include waited children and cannot show continuous contention.
Attempts within one build share load. These fractions are descriptive.

The separate [ordinary .NET 11 suite](portable.json) passed 374 schedules
including all 24 shutdown cases. Five other profiles were outside this
selection. This run used the same ordinary host on CPUs 2 and 3 without
the compiler jobs. It cannot qualify behavior under load.

## Try to disprove the explanation

[Control](control.py) holds reader 3 until at least 1,050 ms after the
client starts shutdown, following a successful report for 2. Delay
sending the stop signal by 350, 0, 0 and 350 ms. Leave the deadline
fixed. Both zero-delay controls returned a 3,768,320-byte prefix as
predicted. We expected two complete but late replies with the delay.
The last gave that error. The first instead hit the report mismatch
above. **Keep that prediction red.** Replacing it with the fourth row
used to erase the miss. Replay now requires successive, disjoint trials
on the same CPU pair.

In reverse 5 the pipe held 38 bytes before the reader consumed the
10 bytes of `written 2\n`. The next snapshot held 28. [Lean](Carry.lean)
proves the count constraint for a single unbuffered reader with append-only
writers. If the snapshots are accurate, zero bytes were appended between
them. A count of 27 would be impossible. The count cannot tell which
lines remained or whether either write succeeded.

## Repeat

Use the [tool versions and build instructions](../late/#repeat), with
the same .NET hosts, Blood 0.0.19 and native Rattle compiler inputs from
35bd8677. The archived Linux x86-64 run used .NET SDK 11.0.101,
runtime 11.0.1, server GC and four CPUs of quota. From the repository
root, the tests should pass. The final command **should exit 1** with
eight loaded failures and one control prediction miss.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=tests.server.shutdown.mixed_clock
p="$m.pressure"
d=tests/server/shutdown/mixed_clock/pressure
python -B -m unittest "$p.test_pressure" "$p.share.test_share" "$m.runtime_async.test_visibility"
python -B -m "$p.share.replay"
```

For a fresh run keep the `apps` array, output directory `out`, execution
root `base` and graph file `graph` from the linked instructions. Reserve
the timing host exclusively. Use a fresh compiler tree per episode.
Capture both statuses even on failure. The controls with forced writer
order are separate from the offset controls.

```bash
root=$(mktemp -d /dev/shm/wirelab-share.XXXXXXXX)
export TMPDIR="$root"
for n in one two; do
  bash "$d/prepare.sh" "$root/$n" "$base" 35bd8677 || exit 1
  opts=()
  if test "$n" = two; then opts=(--reverse); fi
  status=0
  python -B -m "$p.share.capture" "${apps[@]}" "$root/$n" "$graph" "${opts[@]}" >"$out/$n.jsonl" || status=$?
  echo "$n status $status"
  opts=()
  control=controls
  if test "$n" = one; then control=reverse; opts=(--reverse); fi
  python -B -m "$m.runtime_async.report.capture" "${apps[@]}" --controls "${opts[@]}" >"$out/$control.jsonl" || exit 1
done
taskset -c 2,3 python -B -m "$p.share.control" "${apps[1]}" >"$out/offset.jsonl"
python -B -m "$p.share.replay" "$out"
```
