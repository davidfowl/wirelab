# What do zero-byte reads and buffer returns save?

[Deployment baseline](../../../) · [Reader on main](../) · [Issue #296](https://github.com/davidfowl/wirelab/issues/296)

## Eight rounds with 1,000 active connections

**C# used 24.9% less memory with the shared runtime and 51.9% less
with Native AOT.** Every C# deployment finished below its smallest
original last-reply reading in every round. The identical shared build
ran twice per round. The two medians differ by 0.08 MiB. Native AOT
still used about twice as much memory as nginx with the sockets open.

| Build | Old MiB | New MiB | GET/s | CPU µs/GET | Release p99 ms | Dispatch p99 ms | Exchange p99 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| C# .NET 11 | 66.27 | 49.80 | 40,910 | 47.70 | 45.71 | 19.12 | 42.44 |
| Same C# executable | 65.81 | 49.72 | 36,578 | 49.61 | 52.43 | 20.34 | 48.83 |
| C# self-contained | 66.53 | 51.19 | 33,685 | 64.35 | 65.10 | 27.53 | 57.43 |
| C# trimmed | 60.75 | 39.78 | 36,498 | 66.88 | 68.64 | 26.84 | 62.81 |
| C# Native AOT | 36.17 | 17.42 | 60,622 | 25.14 | 34.17 | 20.06 | 30.46 |
| Blood | 2.10 | 2.10 | 55,405 | 21.45 | 26.85 | 19.72 | 19.55 |
| Native Rattle | 1.76 | 1.77 | 33,007 | 32.44 | 50.98 | 32.00 | 33.55 |
| nginx, four workers | 8.78 | 8.76 | 43,096 | 40.15 | 32.38 | 23.83 | 24.41 |

The new timing results cannot establish a speed ranking. Within the
same round the repeat took 0.49–2.46 times as long as the first launch
of the identical build. Its p99 ranged from 0.17 to 3.20 times the
first launch. All seven distinct builds passed separate [pipeline and
reuse checks](../../../check.py) including 16 Lean-generated histories.

The increase from the initial PUT to 1,000 warmed sockets fell from
21.40 to 4.80 MiB on the shared runtime and from 20.16 to 3.56 MiB on
Native AOT. These are medians of differences within each process.
Warmup includes runtime work. Median Native AOT PSS started at 6.65 MiB,
reached 10.21 MiB after warmup and was still 17.42 MiB one second
after client exit. Returning buffers to a pool need not return pages
to the operating system.

[All 64 starts](trials.jsonl) use the original [deployment schedule](../../../run.py).
Each process serves a PUT, a warmup GET per socket and 20 waves of GETs on
those same sockets. Each GET must return the three stored bytes. The next
wave waits for all 1,000 checks. No redials. This gives 1,280,000 timed
requests across eight entries, plus 64,000 warmups.

The [original archive](../../../trials.jsonl) used the C# library at
[561e1983](https://github.com/davidfowl/wirelab/tree/561e1983).
We rebuilt all four deployments at
[51223297](https://github.com/davidfowl/wirelab/tree/51223297).
The application and client source trees are unchanged. The server gained
a Linux socket watcher and other changes besides buffer management.
The two captures ran at different times. The Go load driver, native
Rattle store and verdict, Blood store and four-worker nginx are the
original binaries. These controls are pinned to compare C# across runs.

PSS is the process share of resident memory at the last reply, before
disconnect. It excludes kernel socket buffers. Server CPU spans the go
signal through the done notification. Throughput uses the shorter
client interval around the 20 wave barriers. Release
p99 includes client dispatch. Exchange p99 starts when writing begins
and still includes transport and client verification. Each column is a
median of eight starts. Percentiles from separate intervals do not add.

## Same watcher, three readers

**The savings on warmed connections came from returning the buffers.**
[Counting individual objects](live/) found 2,000 byte arrays of shallow
size 8,216 with readiness alone and 17 after returning the buffers.
Both the paused and last-reply readings for the
shipping JIT were lower than all three other entries in every round.

| Reader | Live heap MiB | 8,216-byte objects | Paused MiB | Wake p99 ms | Last reply MiB | Active GET/s | CPU µs/GET | Active p99 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Stock | 18.61 | 2,000 | 57.12 | 37.54 | 69.44 | 30,825 | 69.26 | 54.29 |
| Wait | 18.62 | 2,000 | 57.27 | 61.47 | 68.81 | 42,882 | 50.71 | 47.23 |
| Both | 3.09 | 17 | 38.70 | 86.95 | 49.96 | 26,766 | 83.79 | 71.57 |
| Repeat | — | — | 58.41 | 54.49 | 69.28 | 37,338 | 58.54 | 54.04 |

Each timing and PSS cell is a median of four starts. Across 320,000
active GETs the shipping reader took 85.88 µs of total server CPU per
GET versus 68.37 and 59.06 for stock and its repeat. That is **34.8%
more CPU** than the mean of the two controls. Against Wait it took
48.2% more CPU overall, with per-round ratios of 2.17, 2.17, 0.78
and 1.33. The [longer trial](../#cost-of-returning-buffers) saw a
2.7% increase versus its controls. Short starts include more first-use
work per GET. This run cannot separate that cost from host contention,
pool traffic or clearing. The CPU target stays open.

All three readers passed the [suffix, half-close and pipeline checks](../../check.py).
The additional wake launches verified 16,000 measured responses.
The JIT experiment does not isolate the effect on Native AOT.

The [second experiment](active.jsonl) keeps the Linux watcher constant.
Each of four rounds contains the following entries in a different order.

* **Stock** is the watcher before the reader change, at
  [ad40fd5c](https://github.com/davidfowl/wirelab/tree/ad40fd5c).
  It parks with a positive-size read. **Repeat** uses that exact binary.
* **Wait** uses the shipping zero-byte read and defers the first rent.
  A disposable copy omits only the call to release buffers on suspension.
  It returns them when the connection ends.
* **Both** is the same JIT build as in the eight-round rerun. On suspension
  it clears and returns the input, any split-line scratch and the response
  staging array. An immediate completion retains the leases.

The [wake runs](wake.jsonl) use 16 concurrent warmers and one measured
wave after at least two seconds of quiet. The active runs use serial
warmup and 20 waves. The [GC samples](profiles.json) use a fresh process
per distinct build and a forced collection after 20 waves. Each must
show 1,000 live Wire and WatchedStream instances. The original
grouped counts in profiles.json were 2,001 and 18. Each included one
1,560-byte object. The table uses the corrected [node counts](live.json)
regardless of ownership. Live heap totals are unchanged. See the
[lease check](../audit.py) for connection ownership. No diagnostics ran
on the timed processes.

## Reproduce

Replay from the repository root.

```bash
source env.sh
pkg=bench.deployment.heap
python -B -m "$pkg.sustained.split.report"
python -B -m "$pkg.sustained.split.live.report"
python -B -m unittest "$pkg.sustained.split.test_split" "$pkg.test_heap" bench.deployment.test_deployment bench.scale.active.test_active
```

For new captures, follow the [Linux build instructions](../../../#reproduce-on-linux-x64)
with SDK 11.0.101, runtime 11.0.1 and server GC, including Native AOT.
Use 51223297 for C# and the original comparison binaries in an absolute
`$out`. Replaying against the original requires matching control digests.
The driver and server share four CPUs of quota with affinity to CPUs 0–4.
As before, nginx reported that supplementary group setup was unavailable
in the private namespace. The driver requires four workers and a master.
Keep diagnostic files private. Only aggregate counters go into the report.

```bash
set -eu
source env.sh
pkg=bench.deployment.heap
umask 077
work=$(mktemp -d)
mkdir -p "$work/arms/"{stock,wait} "$work/profiles"
ln -s "$out" "$work/arms/both"
for name in stock wait; do
  rev=ad40fd5c
  if [ "$name" = wait ]; then rev=51223297; fi
  root="$work/arms/$name"
  git archive "$rev" src/csharp comparison/boundary/csharp Directory.Build.props | tar -x -C "$root"
  if [ "$name" = wait ]; then
    test "$(grep -Fc 'if (!ready.IsCompleted) ReleaseBuffers();' "$root/src/csharp/Wire.cs")" = 1
    sed -i '/if (!ready.IsCompleted) ReleaseBuffers();/d' "$root/src/csharp/Wire.cs"
  fi
  for file in active rattle rattle.verdict blood nginx native trim self; do
    ln -s "$out/$file" "$root/$file"
  done
  (cd "$root" && dotnet publish comparison/boundary/csharp -c Release --disable-build-servers -o jit)
done
run_store() {
  taskset -c 0-4 unshare --user --map-root-user --net python tools/netns.py python -B -m "$@"
}
run_store bench.deployment.run "$out" "$work/trials.jsonl" --profile full
run_store bench.deployment.check "$out" "$work/trials.jsonl"
python -B -m "$pkg.sustained.split.profiles" mark "$work"
run_store "$pkg.check" "$work/arms"
run_store "$pkg.compare" "$work/arms" "$work/active.jsonl" --active
run_store "$pkg.compare" "$work/arms" "$work/wake.jsonl"
dotnet tool install dotnet-gcdump --version 11.0.756701 --tool-path "$work/bin"
export PATH="$work/bin:$PATH" DOTNET_ROLL_FORWARD=Major
for name in stock wait both; do
  run_store "$pkg.capture" "$work/arms/$name" "$work/profiles/$name" open
done
python -B -m "$pkg.sustained.split.profiles" reduce "$work"
python -B -m "$pkg.sustained.split.report" "$work"
```
