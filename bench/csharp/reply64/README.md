# Can the watched socket send 64 KiB without saving both buffers?

Before measuring, keep the .NET 11 stored response and existing
gather send. RFC 9112 §§6.3 and 9.3.2 require complete ordered
responses. A positive send consumes exactly that prefix. On a
would-block result, save only the two remaining slices before the
existing wait. The one active writer owns them through completion.
Keep checks before and after the paired write on the same absolute
deadline, inline at the call site. Keep the same event handling,
cancellation, slot transitions, terminal error and body bytes.

Compare the unmodified store, this private implementation and the
pinned nginx sendfile configuration with the existing 64 KiB scale
workload. Use two copies per server in both orders. In each order
require the slower candidate to beat the faster stock by at least
10% and by more than stock spread. Also check the same rule against
nginx, report client scheduling separately and keep misses. No
listener integration without these results and the server checks.

## Next decision after the two send orders

The two send orders disagreed. The previous [observer](../watch_ledger/)
found 4,665 of 4,755 pool submissions followed the rolling cost rule
on 64 KiB replies. Try the other end of that exchange **without**
the writer edit. Preserve the 200 µs budget check after the first
operation, the forced pause, the cap for blocked owners, standby
and takeover. Let a ready reader continue directly up to that
budget check even when earlier work had a high rolling cost.
A single callback may run past the budget. Keep early sharing
for writers. Keep the prior eight-probe blocked-handler check.

Use the existing [four-window comparison](../buffered_head/) in
stock, reader, reader, stock order. Keep the full CPU gate and
flat compilation counters for a quiet claim. Compare early and
warmed windows separately. A warmed interval can still contain
compilation. Require the cumulative gate as well as both late gates.
Retain every miss. No production decision on instrumented results.

## Writer result at 3d50286b

Keep the current gather send. [The local change](local.patch)
retained the array pair and sent the same two slices as before.
Only the would-block path stored them on the writer. The
[older stack experiment](../stack_pair/) replaced list marshalling
entirely and missed its CPU gate. This implementation keeps the
BCL call, including the status code and retry path, and inlines
the paired ResponseDeadline checks into DispatchAsync.

| Order | Stock µs/GET | Local µs/GET | nginx µs/GET |
|---|---:|---:|---:|
| [Forward](1.jsonl) | 379.95, 200.78 | 466.85, 249.00 | 50.35, 58.63 |
| [Reverse](2.jsonl) | 452.35, 171.42 | 327.27, 85.83 | 53.74, 55.13 |

All four CPU decisions failed. In the first order, both paired
comparisons favored stock. Both reversed pairs favored local.
Each process served 5,000 warmup and 20,000 measured requests on
four sockets. The [scale client](../../scale/main.go) validated
the length, transfer mode, status and body. Matched JIT threads
accounted for 8.89–217.52 µs per .NET GET inside the process CPU
bracket. The client accumulated 72.74–443.28 µs of runnable wait
per .NET GET across matched tasks. These waits overlap. The report
keeps client CPU, elapsed throughput, client p99 and sampled PSS
separate. The host was shared and very busy. Keep these costs
separate from settled, dedicated-host performance.

The comparator uses the [pinned nginx build](../../../comparison/boundary/build-nginx.sh)
at 52f869bc2629281372a8cf5756881d467afec23b, one process and
sendfile on. The actual executable and driver hashes match
[the recorded runs](../../scale/copy_path/trials.jsonl).
nginx serves a file and C# an existing byte array. The
[copy comparison](../../scale/copy_path/) already found a
difference with sendfile off. These measurements cover complete
servers, including their distinct storage and redial policies.
They do not compare four nginx workers or isolate send CPU.

## Reader result

Keep the existing watch. The [reader-only edit](reader.patch)
is called `early` in the [records](trials.jsonl). Neither half
passed either CPU gate or its cumulative gate. The final window
recorded 1,016.82 and 230.27 µs/GET for stock against 304.36 and
196.05 for the reader. Even a zero-cost candidate cannot beat that
stock spread. The original eight independent requests all finished
during a two-second handler hold in [both builds](held.jsonl).
These observations cannot establish fairness for arbitrary handlers.

Only one of sixteen windows had unchanged method count, IL bytes
and JIT ticks across the process clock. In that third window of
the first reader trial, the matched .NET Tiered JIT thread still
used 1,307,628,852 ns between strictly interior samples. A flat
completion counter cannot exclude JIT work in progress. There was
no complete matched quiet set. This shared host cannot answer the
warmed, dedicated-machine #295 question. Use a quiet comparison
before spending more time on either edit.

Replay the [existing scale rules](../../scale/copy_path/) and
[§673 controls](../buffered_head/), including the intentional
dropped-read failure. The deadline and socket experiments keep the
existing timing thresholds. The first local replay shadowed the
split checker with a Boolean. Renaming the variable fixed replay
without changing any observations.

```sh
source env.sh
python -B -m unittest bench.csharp.stack_pair.test_report bench.scale.copy_path.test_report bench.csharp.buffered_head.test_report
lean -DwarningAsError=true bench/csharp/stack_pair/Suffix.lean
python -B -m bench.csharp.reply64.report
```

## Native repeat

Linux x64, .NET SDK 11.0.101 and runtime 11.0.1, server GC, stock
tiering, Go 1.27.5 and Lean 4.19.0. Use fresh scratch outside the
checkout. Set `client` and `nginx` as in [copy_path](../../scale/copy_path/)
and `hook` and `checker` to the Hook.dll and stock/check directory
from [§673](../buffered_head/). This host denied network namespaces
with EPERM. We used the shared timing lock, exclusive loopback ports
and CPUs 0–1 after the launcher failed.

```sh
set -e
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
r=$(mktemp -d)
b=$PWD/bench/csharp/reply64
mkdir "$r/tree"
git archive 3d50286b global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$r/tree"
app="$r/tree/comparison/boundary/csharp"
build_reply_store() { dotnet build "$1" -c Release --disable-build-servers -o "$2" -v:q; }
build_reply_store "$app" "$r/stock"
for arm in local early; do
    patch=local
    if [ "$arm" = early ]; then patch=reader; fi
    git -C "$r/tree" apply "$b/$patch.patch"
    build_reply_store "$r/tree/src/csharp/Http11" "$r/$arm"
    cp "$r/stock"/Store.{dll,deps.json,runtimeconfig.json} "$r/$arm"
    if [ "$arm" = local ]; then git -C "$r/tree" apply -R "$b/$patch.patch"; fi
done
(cd "$r" && sha256sum stock/Http11.dll local/Http11.dll stock/Store.{dll,runtimeconfig.json,deps.json} >manifest)
for order in 1 2; do
    python tools/netns.py taskset -c 0,1 python -B -m bench.csharp.reply64.run "$r" "$client" "$nginx" "$order" > "$r/$order.jsonl"
done
for arm in stock early; do
    mkdir "$r/$arm/check"
    cp "$checker"/AllocationProbe.{dll,deps.json,runtimeconfig.json} "$r/$arm/Http11.dll" "$r/$arm/check/"
done
m=bench.csharp.buffered_head
python tools/netns.py taskset -c 0,1 python -B -m "$m.control" "$r" --held > "$r/held.jsonl"
python tools/netns.py taskset -c 0,1 python -B -m "$m.capture" "$r" "$hook" "$client" > "$r/trials.jsonl"
python -B -c 'import sys, pathlib; from bench.csharp.buffered_head.control import controls; controls(pathlib.Path(sys.argv[1]), ("stock", "early"))' "$r" > "$r/split.jsonl"
cp bench/csharp/stack_pair/Check.cs.in "$app/Program.cs"
build_reply_store "$app" "$r/check"
for arm in stock local early; do
    echo "$arm"
    cp "$r/$arm/Http11.dll" "$r/check/"
    python tools/netns.py dotnet "$r/check/Store.dll"
done > "$r/controls.txt"
python -B -m bench.csharp.reply64.report "$r"
```

The writer and reader were compiled in separate exported trees.
Only the shared host and stock libraries were carried over. The
commands use one export and reverse the first patch. Local rebuilds
can have different digests. The replay expects the pinned client,
nginx, checker and hook, and cannot detect systematic relabeling.

[The offset and blocked-send control](../stack_pair/Check.cs.in)
verified nonzero offsets, reused segment storage with cleared
references, and a pending 6 MiB write through completion on each
build. Writer + pair accounted for 200 bytes in this probe.
[Suffix.lean](../stack_pair/Suffix.lean) still checks the two
slices after each send. It assumes stable buffers, a valid count
and no consumption on would-block. It does not verify that the
compiled writer stored the right suffix. The existing blocked-send
case need not split in the middle of the response head.

Replacing the fourth forward sample with the first, substituting
stock hashes for the local sender and setting client CPU to zero
failed replay with sample, identity and process CPU errors. Codex
root independently reproduced the 29 tests and all CPU misses
with Lean at 3aa289d6. The native launches were not repeated.

The reader uses the existing [socket watch model](../../../tla/SocketWatch.tla).
Both dispatch branches still claim each side once in Batch.Take
before direct execution or queuing. The model represents direct
execution in Take, and pool execution specifically after TakeOver.
It omits ordinary cost-based pool decisions. The run therefore
checks the unchanged core ownership and wake protocol only.
It assumes strongly fair collection and weakly fair ownership and
processing steps, and excuses a stuck handler from eventual service.
It omits actual durations, scheduler fairness in the runtime and
kernel send behavior. TLC completed without error at three connections
and two sends each, with 44,109 distinct states. The 96 MiB heap
triggered a low-memory warning during liveness checking.
Run TLC from the repository root.

```sh
java -jar "$TLC_JAR" -workers 1 -config tla/SocketWatch.cfg tla/SocketWatch.tla
```
