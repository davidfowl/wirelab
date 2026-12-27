# What remains after returning the buffers?

[Heap samples](../live.json) · [Eight-round comparison](../) · [Per-node reader](Program.cs)

**The largest single type is the .NET 11 runtime async continuation.**
With 1,000 warmed connections, 6,041 objects use 1,051,872 bytes, 32.5%
of the 3,236,783-byte managed graph. One thousand each occupy 96, 104,
112, 160 and 448 bytes. Together those five size classes use 920,000
bytes. The graph does not identify the C# method responsible for each
size. A connection can retain a chain of suspended calls while it waits.

| Managed bytes | Ready | Before first GET | Between GETs | Closed + 1 s |
|---|---:|---:|---:|---:|
| Runtime continuations | 131,472 | 1,051,512 | 1,051,872 | 131,712 |
| Other selected async tasks and continuations | 147,888 | 147,888 | 147,888 | 147,888 |
| Cancellation callbacks, registrations, sources and timers | 96 | 496,096 | 496,096 | 96 |
| Socket, context, handle and addresses | 760 | 400,760 | 401,160 | 401,160 |
| Watched streams and read/write sides | 336 | 336,336 | 336,000 | 336 |
| Wire | 0 | 232,000 | 232,000 | 0 |
| Slot | 73,728 | 73,728 | 73,728 | 73,728 |
| Accept operations and awaitable socket event args | 401,408 | 9,800 | 9,800 | 401,408 |
| Byte arrays with shallow size 8,216 | 8,216 | 8,216 | 139,672 | 106,808 |
| Everything else | 358,360 | 313,228 | 348,567 | 487,357 |
| **Total** | **1,122,264** | **3,069,564** | **3,236,783** | **1,750,493** |

Each column is a fresh shared-runtime store using the same executable as
the [deployment rerun](../trials.jsonl). These are separate forced-GC
observations. The startup probe has disconnected at ready. The cold
sample precedes all HTTP requests on 1,000 accepted sockets. The warm
and closed samples follow a PUT, 1,000 warmup GETs and 20,000 checked
GETs. The warm graph has 1,000 Wire instances and no Http11.HttpRequest
or Http11.HttpResponse nodes. The closed graph has zero Wire instances.
Socket objects can outlive their descriptors. This check cannot tell
whether an individual socket has been disposed.

The difference between ready and warm is about 2.06 KiB per peer.
Some accept operations disappear when slots become active. The difference
includes runtime work, shared structures and pooled arrays. These are
shallow managed bytes, separate from process PSS and kernel memory.

## Why the earlier count changed

The grouped report prints a representative size and a count. Multiplying
40 by 6,041 gives only 241,640 bytes for the continuations. Likewise, the
18 byte arrays under 8,216 include one 1,560-byte object. The corrected
count is 17. Both controls have 2,000 instead of 2,001. This resolves
the size bucket. A shallow size alone cannot identify ownership or exact
payload length because of alignment. The [lease audit](../../audit.py)
checks connection ownership separately. Historical aggregate data stay
available for comparison.

The server library sets [runtime-async=on](../../../../../../src/csharp/Http11/Http11.csproj).
The measured Native AOT store and its debug symbols shared a build ID.
The symbols include AsyncCallable and Resume for Fill, RequestLine,
Session and RunSessionAsync. The heap numbers here apply to the JIT
process only. See also the [runtime async comparison](../../../../../csharp/runtime_async/).

## Reproduce

Run the [parent capture](../#reproduce) first. Keep its private
`$work/profiles` and use the same absolute `$out`, `$work`, `$pkg` and
`run_store` function. The tool version is 11.0.756701. The collector
runs against local synthetic processes. Keep all dump files private.

```bash
for name in ready cold closed; do
  run_store "$pkg.capture" "$out" "$work/profiles/$name" "$name"
done
tool=$(dirname "$(find "$work/bin/.store/dotnet-gcdump" -name dotnet-gcdump.dll -print -quit)")
dir=bench/deployment/heap/sustained/split/live
dotnet build "$dir" -c Release --disable-build-servers -p:ToolDir="$tool"
for name in ready cold both closed stock wait; do
  dotnet "$dir/bin/Release/net11.0/Live.dll" "$work/profiles/$name/live.gcdump" > "$work/$name.json"
done
python -B - "$work" <<'PY'
from pathlib import Path
import json, sys
from bench.deployment.heap.sustained.split.live.report import PHASES
folder = Path(sys.argv[1])
rows = {k: json.loads((folder / f"{k}.json").read_text()) for k in PHASES}
(folder / "live.json").write_text(json.dumps(rows, indent=2) + "\n")
PY
python -B -m "$pkg.sustained.split.live.report" "$work/live.json"
readelf -n "$out/native/Store" "$out/native/Store.dbg" | grep 'Build ID'
nm "$out/native/Store.dbg" | grep ' t .*<AsyncCallable>Http11_Wire__Session$'
```

Replay the archived counts without a dump.

```bash
python -B -m bench.deployment.heap.sustained.split.live.report
python -B -m unittest bench.deployment.heap.sustained.split.live.test_live
```
