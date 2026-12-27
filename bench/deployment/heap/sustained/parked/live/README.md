# What stays on the heap between requests?

**A waiting peer lost one 96-byte continuation.** The [session](https://github.com/davidfowl/wirelab/blob/5a9b73d4/src/csharp/Server.cs#L758-L774)
now waits for bytes itself, before calling the request-line reader.
Both releases use .NET 11 runtime async. [The inspector](layout.py) checks
the compiled bodies of `Session`, `RequestLine` and `Fill` against the
libraries used in the measurements.

We compared the public C# store at [61ffac65](https://github.com/davidfowl/wirelab/tree/61ffac65)
and [5a9b73d4](https://github.com/davidfowl/wirelab/tree/5a9b73d4).
Both already used zero-byte reads and returned buffers to the pool.
See the [earlier experiment](../) for the other layout we considered
and the [allocation and CPU trials](../../../../../csharp/continuations/)
for the cost per request. This experiment counts objects that survive a
collection in the JIT server. Native AOT has a separate runtime.

## With 1,000 open connections

| Live managed bytes | Before, pair 1 | After, pair 1 | Before, pair 2 | After, pair 2 |
|---|---:|---:|---:|---:|
| Continuations | 1,051,552 | 955,512 | 1,051,552 | 956,072 |
| Cancellation and timers | 496,096 | 496,096 | 496,096 | 496,096 |
| Sockets, handles, contexts and endpoints | 401,160 | 401,160 | 401,160 | 401,160 |
| Stream wrappers | 336,000 | 336,000 | 336,000 | 336,000 |
| Wire objects | 240,000 | 240,000 | 240,000 | 240,000 |
| Byte arrays of object size 8,216 | 73,944 | 82,160 | 90,376 | 188,968 |
| **Whole graph including other groups** | **3,162,773** | **3,074,319** | **3,179,417** | **3,204,425** |

The [histograms](graphs.jsonl) show 1,000 continuations of size 96
before and zero after in both pairs. Each still has 1,000 of size 448.
Size alone cannot identify the method that suspended. A [second diagnostic](methods/) linked each
448-byte object to Session and checked the entire caller chain.

Whole-graph bytes fell by 88,454 then rose by 25,008. In the second
pair 12 extra array objects added 98,592 bytes, more than the 95,480
saved on continuations. Other groups added 21,896 bytes. The process
also holds native and unused committed memory. Before collection, Linux
proportional set size (PSS) moved from 50,324 to 49,552 KiB and from
50,768 to 50,484 KiB. Two pairs cannot establish a process memory trend.

## Who owns the arrays?

**Follow-up.** [Eight more dumps](methods/#what-did-not-repeat) confirmed
zero direct Wire references to these buffers. Five to seven arrays per
dump had unknown owners, and one socket count differed from expectation.
The counts below apply to the original two ownership captures.

In [two further launches](owners.jsonl), we took a heap dump just after
the GC graph. [ClrMD](../../../Reader/Heap.cs) followed direct references
to arrays with exactly 8,192 payload bytes and read socket disposal flags.

| After the change | Open | One second after disconnect |
|---|---:|---:|
| Wire objects | 1,000 | 0 |
| 8 KiB arrays held by the shared pool | 11 | 10 |
| 8 KiB arrays held by Wire input, output or split line | 0 | 0 |
| Other 8 KiB arrays | 0 | 0 |
| Socket objects | 1,003 | 1,003 |
| Of those, disposed | 2 | 1,002 |

The listener stays open. Counting socket objects would substantially
overstate the number still in use. These snapshots cannot establish
how long disposed objects stay reachable, or who owned arrays in a
different launch.

The after-change graphs at [readiness](ready.jsonl) had 1,121,378
and 1,120,950 bytes. A second after disconnect the two [closed graphs](graphs.jsonl)
had 1,722,951 and 1,760,289 bytes. The socket group still occupied
401,160 bytes. The accept group returned from 9,800 to its initial
401,408 bytes as the [1,024 slots](https://github.com/davidfowl/wirelab/blob/5a9b73d4/src/csharp/Server.cs#L85-L112)
went back to accepting. The group includes reusable socket event objects.

## Reproduce

From the repository root, check all 14 saved graphs and the negative controls.

```sh
pkg=bench.deployment.heap.sustained.parked.live
python -B -m "$pkg.report"
python -B -m unittest "$pkg.test_live"
```

Each graph uses a fresh process. Pair two reverses build order.
After the readiness probe we wait one second. For each traffic run we
store three bytes, warm 1,000 connections with one GET each, then
verify 20 waves of 1,000 GETs on those connections. The Go driver
holds them open until released. We collect once per server, either at
readiness, while open, or one second after the driver exits.
`dotnet-gcdump` induces a full GC. The [reader](../../split/live/Program.cs)
requires an unsampled 64-bit graph. Other compilation overlapped on a
separate CPU, so these runs make no timing claim.

To collect new samples use Linux x64, SDK 11.0.101, runtime 11.0.1,
server GC, Go 1.27.5, binutils and four available CPUs. Use private
scratch space outside the checkout with room for a process dump.
The capture deletes temporary diagnostics on normal exit. Keep raw
diagnostics private even if interrupted.

```bash
set -euo pipefail
source env.sh
umask 077
work=$(mktemp -d)
export DOTNET_ROLL_FORWARD=Major DOTNET_PROCESSOR_COUNT=4 XDG_DATA_HOME="$work/local"
pkg=bench.deployment.heap.sustained.parked.live
d=bench/deployment/heap
for tool in dotnet-gcdump dotnet-dump dotnet-trace; do
  dotnet tool install "$tool" --version 11.0.756701 --tool-path "$work/bin"
done
export PATH="$work/bin:$PATH"
tools="$work/bin/.store"
gcd=$(dirname "$(find "$tools/dotnet-gcdump" -name dotnet-gcdump.dll -print -quit)")
dumpdir=$(dirname "$(find "$tools/dotnet-dump" -name Microsoft.Diagnostics.Runtime.dll -print -quit)")
tracedir=$(dirname "$(find "$tools/dotnet-trace" -name Microsoft.Diagnostics.Tracing.TraceEvent.dll -print -quit)")
dotnet build "$d/sustained/split/live" -c Release --disable-build-servers -p:ToolDir="$gcd"
dotnet build "$d/Reader" -c Release --disable-build-servers -p:TraceToolDir="$tracedir" -p:DumpToolDir="$dumpdir"
go build -o "$work/active" bench/scale/active/main.go
for rev in 61ffac65 5a9b73d4; do
  root="$work/$rev"
  mkdir "$root"
  git archive "$rev" global.json Directory.Build.props comparison/boundary/csharp src/csharp | tar -xC "$root"
  ln "$work/active" "$root/active"
  (cd "$root" && dotnet publish comparison/boundary/csharp -c Release --disable-build-servers -o "$root/jit")
done
capture() {
  unshare --user --map-current-user --keep-caps --net python tools/netns.py \
    taskset -c 0-3 python -B -m "$pkg.capture" "$work" "$@"
}
capture
capture --ready
capture --owners
python -B -m "$pkg.layout" "$work"
python -B -m "$pkg.report" "$work"
```
