# What does an idle C# connection hold?

[Memory target #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Deployment comparison](../) · [Read lease model](../../csharp/idle_buffers/input/) ·
[Replay](report.py)

**Historical baseline.** The [current listener and CPU regression](sustained/)
follow this experiment. The results below describe the earlier builds.

**Two 8 KiB arrays after a small GET.** One belongs to the pending read.
The other holds the previous response head. A zero-byte read lets the
first go while the server waits. Returning both cut median quiet process
memory from 55.8 to 38.2 MiB for 1,000 connections on the Linux watcher.
The same change had the highest p99 under repeated traffic. Both
changes were experimental at this revision.

## The Linux watcher

We built three copies of the [same public store](../../../comparison/boundary/csharp/)
at [ad40fd5c](https://github.com/davidfowl/wirelab/tree/ad40fd5c).
Every [heap sample](watch/profiles.json) had 1,000 live WatchedStream
objects, so the default Linux path ran. Each sample follows a PUT,
a warmup GET per connection and 20 waves of checked GETs on those sockets.
We measured [quiet memory and wakeup](watch/wake.jsonl) and
[repeated traffic](watch/active.jsonl) in separate uninstrumented launches.

| Change | Live heap MiB | Arrays in 8,216 row | Quiet PSS MiB | Wake p99 ms | Active GET/s | Active CPU µs/GET | Active p99 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| Stock | 18.61 | 2,001 | 55.80 | 59.71 | 38,267 | 52.83 | 49.45 |
| Release input | 10.88 | 1,013 | 48.18 | 38.13 | 43,629 | 49.71 | 46.00 |
| Release both | 3.02 | 11 | 38.18 | 51.57 | 36,532 | 59.35 | 64.64 |
| Same stock executable again | — | — | 58.69 | 60.34 | 47,387 | 43.83 | 40.68 |

The array column preserves the original grouped tool output. The row
label 8,216 is a representative object size. Other sizes can be grouped
under it. Use the [per-object follow-up](sustained/split/live/) for exact
shallow sizes in the later run. The separate ClrMD ownership walk below
checks actual array lengths where a process dump was collected.

Heap counts are single observations after a forced collection. Timing
and proportional set size (PSS) are medians across four rounds. Both
changes used less quiet PSS than either stock launch in every round.
The two stock CPU results span the input-only result. These data support
a memory saving. They cannot establish equal or better performance.

### What changes while a socket waits?

The [experiment](build.py) reuses the [zero-byte read](../../csharp/idle_buffers/input/build.py)
on listener-owned NetworkStream and [WatchedStream](../../../src/csharp/SocketWatch.cs)
connections. This experiment left the production library unchanged.

1. [Wire.Fill](../../../src/csharp/Wire.cs) serves any unread suffix first.
   Only a listener slot waiting for the next head can take this path.
   A request body, a partly read head and a borrowed stream keep their buffers.
2. Start a read into `Memory<byte>.Empty`. Keep the buffers on immediate
   completion. If the wait suspends, clear and return the input array.
   The second variant also releases the [response head](../../../src/csharp/ResponseBuffer.cs)
   after its last write has completed.
3. Reacquire the input array even on cancellation. A retiring slot may
   still need to read queued bytes under the original header deadline.
   Zero bytes of space tell us nothing about EOF. A positive-size read
   decides whether bytes arrived or the peer ended its side.

All three builds passed the [suffix and half-close check](check.py),
fixed and chunked pipelines with and without Expect, replacement, 12
length pipelines and 16 eight-request Lean-generated histories. They
also passed the watcher suite on Linux and the portable fallback, plus
15 retirement, 16 cancellation and two explicit disposal checks each.
The [Lean model](../../csharp/idle_buffers/input/Wait.lean) covers the
input lease. The tests exercise the compiled variants. Neither proves
the writer lifetime or the kernel's readiness behavior.

## Where did the bytes go?

The first measurements predate the Linux watcher. [Wire](../../../src/csharp/Wire.cs)
rents the input at construction. ResponseBuffer rents its initial storage
on demand. The [configured sizes](../../../src/csharp/ServerOptions.cs)
are both 8 KiB. These [GC samples](profiles.json) used the shared runtime
from the [deployment archive](../trials.jsonl) and its NetworkStream path.
Each row starts a fresh process.

| Point sampled | Live heap MiB | Arrays in 8,216 row | Wire instances |
|---|---:|---:|---:|
| Ready | 1.06 | 1 | 0 |
| Before first request | 10.92 | 1,000 | 1,000 |
| Between requests | 19.17 | 2,000 | 1,000 |
| Release input | 11.46 | 1,013 | 1,000 |
| Release both | 3.57 | 8 | 1,000 |
| Stock, one second after disconnect | 3.22 | 140 | 0 |

* **Open.** A [ClrMD walk](Reader/Heap.cs) of a separate process dump
  taken just after the GC sample matched all 2,000 arrays. Exactly 1,000
  were inputs and 1,000 were response buffers. Pending receive operations
  referenced every input. No buffer belonged to both groups. At 8,216
  bytes each including overhead, these arrays accounted for 81.7% of the
  20,105,549 live bytes.
* **Both released.** All 1,000 connections remained. Eight arrays were
  referenced by the shared pool. None belonged to a Wire.
* **Closed.** No Wire remained. All 140 arrays appeared in pool partitions
  or thread-local slots. Of 1,003 Socket objects, 1,002 were disposed.
  Walking allocated objects identifies references. It cannot prove every
  root or establish long-term retention. PSS also includes unused committed
  space, native allocations and a share of mapped pages.
* **Ordinary collections.** A separate [trace](Reader/Trace.cs) started
  before PUT and included warmup, 20,000 measured GETs and a second after
  client exit. Two Gen 0 and one Gen 1 collection occurred, with no Gen 2,
  induced collections or reported event loss. The last GC heap statistic
  was 15,337,552 bytes. It describes that collection only. Byte arrays
  triggered 73 of 337 sampled allocation ticks. A tick can cover many
  objects of different types. It cannot assign all interval bytes to one type.

The earlier [wake results](wake.jsonl) also show the cost can vary.
Releasing both saved 31–35% of quiet PSS versus stock in paired rounds,
but median wake p99 rose from 53.55 to 82.78 ms. Releasing only input
gave 52.73 ms. The stock repeat gave 47.22 ms.

## How do the other servers wait?

[Four rounds](idle.jsonl) used the same deployments as the parent
benchmark. We counted 1,000 extra server socket descriptors before the
first GET and again between GETs. Every client checked two responses
to `GET /control/links` on one socket and EOF after the second.
These are process totals. Subtracting the ready sample also includes
work such as JIT compilation and pool growth.

| Server | Ready MiB PSS | Before first GET | Between GETs |
|---|---:|---:|---:|
| C# before the watcher | 31.93 | 45.67 | 57.50 |
| Blood | 1.79 | 1.79 | 1.93 |
| Native Rattle | 1.05 | 1.53 | 1.80 |
| nginx, four workers | 8.20 | 8.75 | 8.78 |

[Blood](../../../src/blood/idle.blood) and [Rattle](../../../src/rattle/src/lib.rs)
can park sockets with partial request state and release the worker's
ordinary buffers between visits. See the [waiting policy](../../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection).
Pinned nginx defaults to a [1 KiB header buffer](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_core_module.c#L3630-L3634)
and [tries to free eligible buffers on keep-alive](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L3457-L3502).
The nginx measurements use the file route described in the parent.
The implementation comparison comes from source review. We did not
run nginx's upstream test suite here.

## Reproduce

Replay the aggregates without diagnostic tools or sockets.

```bash
source env.sh
python -B -m bench.deployment.heap.report
python -B -m unittest bench.deployment.heap.test_heap
lean -DwarningAsError=true bench/csharp/idle_buffers/input/Wait.lean
```

For a fresh run, use the [parent Linux x64 build](../#reproduce-on-linux-x64)
for `$out`, .NET SDK 11.0.101, runtime 11.0.1 with server GC and binutils.
The older experiments used [83a89442](https://github.com/davidfowl/wirelab/tree/83a89442)
with identical C# store sources to the parent. Use the current measurement
scripts and extract the server inputs separately. Keep diagnostics in a
private disposable directory. Dumps and traces can contain application
data. Review only aggregate counts for sharing.

```bash
set -e
source env.sh
umask 077
work=$(mktemp -d)
mkdir "$work/watch" "$work/old" "$work/new"
export DOTNET_ROLL_FORWARD=Major XDG_DATA_HOME="$work/local"
for tool in dotnet-dump dotnet-gcdump dotnet-trace; do
  dotnet tool install "$tool" --version 11.0.756701 --tool-path "$work/bin"
done
export PATH="$work/bin:$PATH"
dumpdir=$(dirname "$(find "$work/bin/.store/dotnet-dump" -name Microsoft.Diagnostics.Runtime.dll -print -quit)")
tracedir=$(dirname "$(find "$work/bin/.store/dotnet-trace" -name Microsoft.Diagnostics.Tracing.TraceEvent.dll -print -quit)")
d=bench/deployment/heap
dotnet build "$d/Reader" -c Release --disable-build-servers -p:TraceToolDir="$tracedir" -p:DumpToolDir="$dumpdir"
reader=$d/Reader/bin/Release/net11.0/Reader.dll
git archive 83a89442 src/csharp comparison/boundary/csharp Directory.Build.props | tar -x -C "$work/old"
git archive ad40fd5c src/csharp comparison/boundary/csharp Directory.Build.props | tar -x -C "$work/new"
python -B -m bench.deployment.heap.build "$out" "$work/test" --source "$work/old"
python -B -m bench.deployment.heap.build "$out" "$work/watch/test" --source "$work/new"
heap_run() {
  local module=$1
  shift
  taskset -c 0-4 unshare --user --map-root-user --net python tools/netns.py \
    python -B -m "bench.deployment.heap.$module" "$@"
}
heap_run capture "$out" "$work/ready" ready
heap_run capture "$out" "$work/cold" cold
heap_run capture "$out" "$work/open" open --heap
heap_run capture "$out" "$work/closed" closed --heap
heap_run capture "$out" "$work/natural" trace
heap_run capture "$work/test/wait" "$work/wait" open
heap_run capture "$work/test/both" "$work/both" open --heap
for name in stock both wait; do
  heap_run capture "$work/watch/test/$name" "$work/watch/$name" open
done
for name in open both closed; do
  dotnet "$reader" heap "$work/$name/heap.dmp" > "$work/$name/owners.json"
done
dotnet "$reader" "$work/natural/gc.nettrace" > "$work/natural/stats.json"
heap_run idle "$out" "$work/idle.jsonl"
for folder in "$work" "$work/watch"; do
  heap_run check "$folder/test"
  heap_run compare "$folder/test" "$folder/wake.jsonl"
done
heap_run compare "$work/watch/test" "$work/watch/active.jsonl" --active
python -B -m bench.deployment.heap.report "$work" --reduce
```

The [wake client](../../scale/idle/run.py) uses 16 warmers and waits
at least two seconds per socket before one measured wave. The [active
client](../../scale/active/) uses 20 waves. Each p99 runs from the
client barrier release through response verification and includes client
dispatch. Each matrix rotates four entries through all positions, with
one fresh process per entry. We shared four CPUs of quota with other
work. Use a dedicated host and longer runs before deciding on CPU or
latency. The Linux reader checks the CoreCLR ELF build ID before loading
the local DAC. The field names and shallow sizes depend on the runtime.
