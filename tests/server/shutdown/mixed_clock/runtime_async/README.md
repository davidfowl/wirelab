# When does the next report become visible during a body read?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Earlier samples after EOF](../decision/affinity/)

## Expected behavior before capture

Keep the portable mixed shutdown policy. Pause three 16 MiB writers,
resume 2 then 3 and require their complete bodies, EOF and matching
`written` lines in order within the shared 1,000 ms. Writer 1 must have
an incomplete fixed-length body (RFC 9112 §8). Keep the original stop
allowance of 2,000 ms total and the restart check. Preserve failures.

Use the unmodified .NET 11 Release host. Pair the existing post-EOF
pipe sample with a run that also samples during the read. Alternate the
order within each phase and place either the reader or server on the CPU
shared with native Rattle and Blood builds. Require both compiler tick
counts to advance around each loaded read. Keep controls before and
after both builds. This is a bounded shutdown diagnostic.

Check for a queued line **before** the client has finished reading.
Sample without consuming bytes at the first read reaching 8, 15, 15.75
and 16 MiB, and at socket EOF. The portable reader still checks every
byte and reads the control pipe only after EOF. Counts must never
decrease during a reader's window. Any positive count bounds publication
of the first byte. Attribute a complete line only retrospectively, using
its actual length including LF and the line later consumed. Preserve
reader CPU and runnable wait separately from evidence of publication.
EOF alone cannot identify which report arrived or when.

## Which event came first?

Both misses in the [server GC run](server.jsonl) involved writer **3**.
All sixteen writer 2 reports matched. Neither trial establishes the cause
of [the original writer 2 mismatch](https://github.com/davidfowl/wirelab/issues/235).
Keep the [earlier failures](../CONTENTION.md) and the [late stop](../decision/affinity/completion/runtime/stop/exit/).

Times in ms. Read CPU and runnable wait are per client thread during
read 3. The other times are relative to the client's stop origin.

| Stop | Shares compiler CPU | Read 3 resumes | Read CPU | Runnable wait | EOF | Result |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| [7](server.jsonl#L7) | Server | 406.6 | 45.78 | 0.30 | 1,293.0 | Full body, interrupted 1 first |
| [11](server.jsonl#L11) | Reader | 291.0 | 52.32 | 728.06 | 1,073.5 | 15,220,736 bytes, short by 1,556,480 |

In stop 7 the pipe was still empty at the full body sample, whose
bracket began **1,019.96 ms** after the stop origin. The first byte
arrived after that empty observation and by the end of the EOF probe
at **1,292.79 ms**. The pipe held 24 bytes. Recovery read
`interrupted 1`, `written 3` and then `stopped TimedOut 0` at 1,436.5 ms.
The first two lines including LF account for all 24 bytes. The empty
sample excludes a report sitting unread since before the client's
deadline. The server may arm its own timer later. A successful write
task still need not publish a report before the reader's deadline.

In stop 11 the pipe held 47 bytes at the short EOF. The portable
reader failed the length check before trying to read a line. Leave
its contents unknown. Runnable wait accounts for much of this read.
The small runnable wait in stop 7 leaves blocked socket time and
server scheduling open. Neither trial measures worker CPU or the
instant a transport task completed.

| Configuration | Ordinary passes | Sampled passes | Reads with both compiler counters advancing | Isolated repeats |
| --- | ---: | ---: | ---: | --- |
| [Repository server GC](server.jsonl) | 8/8 | 6/8 | 16/16 | [2 passed](server-alone.jsonl) |
| [GC setting omitted](default.jsonl) | 7/8 | 8/8 | 15/16 | [1 passed](isolated.jsonl) |

Both native builds exited zero in each episode. Their corresponding
output hashes matched across episodes. In the first, diagnostic build
I omitted `Directory.Build.props` from the .NET archive. This left
`System.GC.Server` absent. [Stop 9](default.jsonl#L9) had no Blood tick
during read 3. In [stop 12](default.jsonl#L12) the observer resumed
47 ms past the deadline. It could no longer order the host signal
against expiry. Both captures and both replays exit **1**. The repeats
cannot erase those failures. The two settings used separate builds,
compiler phases varied and sampling adds work. These small series cannot
estimate the cost of sampling, the effect of GC or a failure rate.

In [server stop 6](server.jsonl#L6) ten bytes were already queued
with 1 MiB left for reader 2. The line later read was `written 2`.
By contrast, in [stop 7](server.jsonl#L7) the pipe was empty when
reader 2 had read the last byte. A post-EOF sample alone would have
shown ten bytes both times.

## Evidence and limits

[ShutdownProbe.ReportAsync](../../../../../tests/library/csharp/ShutdownProbe.cs)
observes the pending body task and writes a line from its finally block.
[The portable schedule](../../../../../conformance/shutdown.py) uses
unbuffered reads and resumes writer 3 only after consuming the second
writer's report. [Capture](capture.py) wraps the same 65,536-byte reads
in sampled trials. Every probe brackets a Linux FIONREAD on the host
pipe. Its byte count is a snapshot. It never consumes a byte.

[Lean](Visibility.lean) bounds arrival by the latest start of an empty
probe and earliest end of a positive probe. [Replay](replay.py) uses
those same optional bounds per reader. Assume one linearization point
per ioctl, a common monotonic clock and no competing reads or read-ahead.
The strict lower bound needs distinguishable timestamps. Use an inclusive
bound if ticks coincide. A missing endpoint supplies no bound.

[TLC](Visibility.tla) reduced a reader window to three probes (half,
last byte, EOF), a first byte and a noninterleaved line through LF per
producer. It checked interval containment, FIFO identity and progress
under weak fairness in 2,440 distinct states. The four negative configs
show a writer 3 report can come first during read 2, EOF can precede
any report and arrival can fall inside either end probe. This abstracts
possible orderings, without modeling runtime scheduling, timeouts or
proving their reachability on .NET. [Tests](test_visibility.py) change
byte counts, report order, clocks and compiler ticks. Equal-sized lines
from different writers remain indistinguishable to the occupancy probe.

Reviewer `native_build` independently replayed [c7dda5db](https://github.com/davidfowl/wirelab/commit/c7dda5db)
and reproduced both misses from the archive. Their fresh server GC
build had different DLL hashes. Its two isolated stops passed at
1,014.9 and 1,034.6 ms. They did not repeat the compiler episode.
Moving the short-write draining signal to 200 ms passed the first
replay even though reader 2 resumed at 8.7 ms. Replay now rejects it.

## Reproduce

Linux x86-64, four CPUs of quota. The client and adapter use CPUs 0
and 1 in alternating placements. Both compilers share CPU 0.
.NET SDK 11.0.101, runtime 11.0.1, Blood 0.0.19, native Rattle
3237c149, Lean 4.19.0 and the pinned TLC jar. The host denied
network namespaces. We coordinated exclusive ephemeral loopback
ports and ran the live checks serially. Start from the repository root.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
p=tests.server.shutdown.mixed_clock.runtime_async
l=tests/server/shutdown/mixed_clock/runtime_async
python -B -m unittest "$p.test_visibility"
# Each archived replay must finish the audit and still exit 1.
for series in default server; do
  status=0
  python -B -m "$p.replay" "$l/$series.jsonl" || status=$?
  test "$status" = 1
done
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
(
set -e; test "$(sha256sum "$TLC_JAR" |cut -d' ' -f1)" = 936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88
lean -DwarningAsError=true "$l/Visibility.lean"
work=$(mktemp -d)
cp "$l"/*.cfg "$l/Visibility.tla" "$work/"
cd "$work"
for name in Visibility EofHasReport TwoBeforeThree EmptyThroughReturn PendingAtEntry; do
  rc=0
  java -Xmx128m -XX:TieredStopAtLevel=1 -XX:+UseSerialGC -cp "$TLC_JAR" tlc2.TLC -workers 1 -seed 1 -fp 0 -config "$name.cfg" Visibility > "$name.out" || rc=$?
  if [ "$name" = Visibility ]; then
    test "$rc" = 0
    grep 'distinct states found' "$name.out"
  else
    test "$rc" = 12
    grep "Invariant $name is violated" "$name.out"
  fi
done
)
```

Use a fresh temporary host and fresh native compiler inputs for
each episode. Follow the [native preparation](../decision/#reproduce)
with source revision `1d343662` and its audited `//:http11` graph.
Use the graph and execution root to prepare the dependencies,
interface, bodies and contracts. Pass the disposable checkout root as
`tree` and the audited JSON as `graph`. Keep the theorem and Blood
checks output paths fresh. These competing builds establish overlap
only. Native publish, verdict and full server qualification are separate.

```sh
host=$(mktemp -d)
git archive 1d343662 src/csharp tests/library/csharp global.json Directory.Build.props | tar -xC "$host"
(cd "$host" && dotnet build tests/library/csharp -c Release)
app="$host/tests/library/csharp/bin/Release/net11.0/Checks.dll"
status=0
python tools/netns.py python -B -m "$p.capture" "$app" "$tree" "$graph" > "$host/run.jsonl" || status=$?
echo "$status" > "$host/status"
python tools/netns.py python -B -m "$p.capture" --isolated "$app" > "$host/alone.jsonl"
python -B -m "$p.replay" "$host/run.jsonl"
```

For the historical diagnostic only, omit `Directory.Build.props` and
pass `--default-gc` to both capture commands. The isolated selection
repeats placement 12 there, 7 and 11 for server GC. The first isolated
repeat called the same plain stop directly. Capture now checks the
expected GC setting in the generated runtime configuration. No external
runtime overrides are assumed. Preserve any new failure even if replay
does not recognize its shape.
