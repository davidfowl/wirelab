# Does a warm socket need two receives?

[Reader on main](../) · [Candidate patch](direct.patch) · [Reproduce the numbers](report.py) · [TLA+ model](model/)

**One receive was enough for every GET in the trace.** On the 1,000-peer
store workload the change still cost 1.1% more CPU overall. Keep the
[290d5859 reader](https://github.com/davidfowl/wirelab/blob/290d5859/src/csharp/Wire.cs)
while [#296](https://github.com/davidfowl/wirelab/issues/296) remains open.

The ordinary reader waits with an empty destination and then asks for
bytes. The experiment keeps that path on first use and on portable
sockets. On subsequent Linux requests the watcher borrows the connection
until completion, tries a positive receive when signalled and returns the
buffers before suspending, including after WouldBlock. A stale report
can therefore cause another rent and return. The public API is unchanged.

## Checked GETs over reused sockets

In four [untimed strace launches](calls.jsonl), 32 warmed sockets each
sent 20 GETs. Each launch of the shipping reader made 1,280 recvfrom
calls. Each direct launch made 640. All four made 640 sendto calls. The
[collector](calls.py) checked the epoll registrations and the driver
checked every payload and kept connections open until tracing stopped.

For timing we used the [same rotation and limits](../#workload-and-replay)
without tracing. The [active results](trials.jsonl) cover 2,592,000
timed GETs on 1,000 sockets per group. CPU is total server process CPU
per GET. Remaining columns are medians over nine groups per row.
Release p99 includes client dispatch. The exchange interval starts when
the client begins writing and ends when it verifies the response.

| Reader | CPU µs/GET | GET/s | Release p99 ms | Dispatch p99 ms | Exchange p99 ms | Last reply PSS MiB |
|---|---:|---:|---:|---:|---:|---:|
| Main | 27.82 | 76,248 | 30.65 | 11.40 | 27.47 | 88.52 |
| Direct | 30.66 | 62,761 | 36.14 | 16.97 | 26.47 | 91.38 |
| Same main executable | 32.80 | 48,366 | 40.80 | 16.14 | 36.32 | 81.43 |

Direct used 1.194, 0.979 and 0.907 times the mean CPU of the two
controls in each round. In the [quiet runs](idle.jsonl) its median PSS
between GETs was 51.01 MiB, against 39.83 and 51.20 MiB. The machine
had four CPUs of shared quota. Other work including builds overlapped
parts of the run. Controls diverged enough to rule out a speed ranking.

## Does response size change the result?

The [four-sender probe](probe.py) separates client and server CPU sets
and rotates through 1,000 persistent sockets. Each of 18 fresh launches
checked 12,000 warmup GETs, 20,000 timed GETs and a final GET per socket
with no redials. This application returns a constant body. It does not
look up a key. Allocations come from the server's managed allocation
counter. The [trial records](prompt.jsonl) include collections and PSS.

| Body | Reader | CPU µs/GET | Allocated B/GET | p99 ms | GET/s |
|---|---|---:|---:|---:|---:|
| 3 B | Main | 74.14 | 387.54 | 1.91 | 16,514 |
| 3 B | Direct | 57.09 | 388.39 | 1.05 | 22,209 |
| 3 B | Repeat | 28.90 | 385.74 | 0.33 | 37,270 |
| 64 KiB | Main | 103.76 | 393.38 | 3.21 | 11,542 |
| 64 KiB | Direct | 64.96 | 387.35 | 2.56 | 14,762 |
| 64 KiB | Repeat | 138.16 | 404.73 | 4.94 | 7,310 |

These are medians over three launches each. With 64 KiB replies direct
used less CPU than the paired control mean in all three rounds, but it
lost to one control in the first round. With three bytes it beat both in
one round and cost more than both in another. Repeat on a quieter host
before attributing any timing difference to the eliminated call.

## What protects progress?

The [lease check](leases.py) covers a split GET, a successor and stop.
It forces a warm receive before the client sends its next request to
exercise WouldBlock and rejects missing clear requests. The prototype
passed both watcher modes, retirement, shutdown, response edges, body
reads and asynchronous write lifetime checks. The store passed the
parent pipeline and history checks. The [model](model/) explored 49
distinct states with weak fairness for the reader and delivery of a data
report. Losing an early report failed progress. Retaining a buffer while
arming failed the release invariant. This bounded result assumes a single
reader and successful pool operations. It excludes cancellation and EOF.
The patch remains experimental. No production source changed.

## Replay and rebuild

```bash
source env.sh
mod=bench.deployment.heap.sustained.receive
python -B -m "$mod.report"
python -B -m unittest "$mod.test_receive"
bash bench/deployment/heap/sustained/receive/model/check.sh ../scratch/tla2tools.jar
```

For a fresh Linux x64 comparison use the same .NET 11.0.101 SDK and
11.0.1 runtime, the [deployment binaries](../../../#reproduce-on-linux-x64)
in an absolute `$out` and a checkout containing 290d5859. Run the
tracer only on your own synthetic stores with strace attachment enabled.
The parent runner labels the candidate `lazy` in trials and idle data.
In the syscall data `lazy` denotes the shipping reader. The report checks
the actual library, application and client digests across both series.

```bash
work=$(mktemp -d)
python -B -m "$mod.probe" "$work/probes"
python -B -m "$mod.leases" --build "$work/probes"
for name in stock direct; do
  root="$work/probes/sources/$name"
  dotnet publish "$root/comparison/boundary/csharp" -c Release --disable-build-servers -o "$root/jit"
  for file in active rattle rattle.verdict nginx blood native trim self; do
    ln -s "$out/$file" "$root/$file"
  done
done
base="$work/probes/sources/stock"
direct="$work/probes/sources/direct"
reader_trial() {
  taskset -c 0-4 unshare --user --map-root-user --net python tools/netns.py python -B -m "$@"
}
reader_trial "$mod.leases" --check "$work/probes"
reader_trial "$mod.calls" --capture "$base" "$direct" --file "$work/calls.jsonl"
reader_trial bench.deployment.heap.sustained.run "$base" "$direct" "$work/trials.jsonl"
reader_trial bench.deployment.heap.sustained.run "$base" "$direct" "$work/idle.jsonl" --idle
reader_trial "$mod.probe" "$work/probes" --output "$work/prompt.jsonl"
python -B -m "$mod.report" "$work"
```
