# Select initial fields once at server registration

[Design and alternatives](https://github.com/davidfowl/wirelab/issues/242) ·
[.NET](https://github.com/davidfowl/wirelab/issues/245) ·
[Blood](https://github.com/davidfowl/wirelab/issues/246) ·
[Rattle](https://github.com/davidfowl/wirelab/issues/248) ·
[Loopback experiment](https://github.com/davidfowl/wirelab/issues/247)

Use the existing full handler when the set of names is dynamic, when
forwarding, or when your policy must inspect every field. For a buffered
handler with fixed needs, declare **every field the application depends
on**, including any used for access decisions. Never treat an undeclared
field as absent. Selection changes application storage only. The wire
reader still validates, counts and applies protocol rules to every line.
Use the parsed authority for routing. Read trailers separately.

## Calling the API

These examples show registration and access inside the handler. The
[executable examples](../../../examples) request no initial fields.
[Selected workload](selected.py) builds copies that use one name.

**C#** — create the immutable selection before listening. The registration
checks names, duplicates and storage bounds. The handler receives a
ProjectedRequest. Its selected strings survive awaits and connection
reuse. Values throws on an undeclared name. Enumerate once and keep the
needed value. A second enumeration scans the selected fields again.

```csharp
var plan = HeaderProjection.Select("X-Trace", "Accept");
await HttpServer.ListenProjectedAsync(options, plan, Handle);

// In Handle(ProjectedRequest request, CancellationToken cancellation)
foreach (var trace in request.Values("X-Trace")) { /* use trace */ }
```

Use HeaderProjection.None for zero names. ServeProjectedConnectionAsync
accepts a caller-supplied stream. The hello example caches private text
replies. Treat their lists as immutable after construction, since a
shared HttpResponse remains mutable by its owner.

**Blood** — project one name or use .None. Check registration before
listening. Implement wire.ProjectedHandler. The method, path, target,
authority, values, body and trailers are scoped borrows. Copy any data
that must escape. Check the count before indexing.

```blood
let .Some(app) = wire.project(App {}, .Some("X-Trace")) else { return 2 }
wire.listen(options, app)?

// In handle(_app: App, req: wire.ProjectedRequest, mut res: wire.Response)
for i in 0..req.selected.len() {
    let value = req.selected.value(i)
    // Use value within the callback.
}
res.text = "Hello World!"
```

A projected path identical to the target borrows it. Most selected
occurrences store only their value. Host retains its name for authority
normalization. A nonempty text reply is mutually exclusive with another
body, hints or a switch. Text that fits goes straight into the reusable
output buffer. A larger reply still stages the bytes for the paired send.

**Rattle** — the handler borrows the plan and owns the selected bytes.
Values returns an error for an undeclared name. An empty iterator means
the declared field was absent. An empty value is one occurrence.
Use into_selected() to move the ordered fields out of the request.

```rust
let plan = HeaderSelection::new(&["X-Trace"])?;
server.serve_selected(&plan, |request| {
    let Ok(values) = request.values("X-Trace") else {
        return Response::new(500, Vec::new());
    };
    for trace in values { /* use trace */ }
    Response::static_text(200, "Hello World!")
})
```

HeaderSelection::none() requests no fields. ServerProtocol also offers
serve_transport_selected. Static text reuses a fixed media-type line.
The writer owns Date, framing, limits, connection state and HEAD suppression.
The line reader checks the same state table per byte and copies each
validated block in one operation.

## Loopback results

Baseline [817c5c1](https://github.com/davidfowl/wirelab/commit/817c5c151105d0c7b69832fb8fc608558b0a1f0b).
Linux x64 shared host. .NET 11.0.101 Release, Blood 0.0.19 with blood build,
Rattle via rustc 1.100.1 -O. Native Rattle was still bootstrapping.
No native verdict or cross-language ranking follows.

[Selected](selected.csv) checks two ordered X-Trace values among 30
unused fields. The original handler scans full headers. The new one
receives just the declared occurrences. The client and server shared one
CPU. Median process CPU per exchange and end-of-run resident memory (RSS)
are shown separately. The paired column is the median of six percentage
changes, so it can differ from the change between column medians.

| Build | CPU µs before → after | Paired CPU | Lower in pairs | RSS KiB before → after |
|---|---:|---:|---:|---:|
| C# | 112.01 → 62.70 | −35.2% | 6/6 | 65,930 → 51,598 |
| Blood | 14.89 → 15.38 | −1.6% | 3/6 | 2,404 → 2,356 |
| Rattle compatibility | 20.31 → 15.44 | −24.9% | 6/6 | 1,712 → 1,536 |

With **32 unused fields**, CPU was sensitive to scheduling. The first
three files are [C#](csharp.csv), [Blood](blood.csv) and [rustc](rust.csv).
The [repeat](pinned/) restricted both processes to one CPU. All rows also
include a small GET, a 4 KiB field and a chunked POST with an observed
trailer. Use [report.py](report.py) to see each case and p99.

| Build | Paired CPU, unrestricted | Paired CPU, one CPU | One-CPU RSS KiB before → after |
|---|---:|---:|---:|
| C# | +12.0% | −29.5% | 65,956 → 50,876 |
| Blood | +15.9% | −8.6% | 2,404 → 2,276 |
| Rattle compatibility | −22.9% | −27.0% | 1,752 → 1,558 |

The longer Blood repeat used 32,768 measured requests per build per pair.
[Small GET](blood-small.csv) was +0.6% paired CPU, [32 unused fields](blood-many.csv)
was −1.1%. The latter case kept RSS at 2,276 vs 2,404 KiB in all pairs.
Treat CPU as essentially tied. Rattle's pinned echo used 5.5% more paired
CPU. The unrestricted wide-field result rose 3.7% and reversed to −11.8%
with affinity. These observations do not establish sustained throughput.

[Separate allocation pass](alloc.csv) counts 4,096 complete TCP exchanges
between two first-request handler entries. Means of two runs, rounded.
C# uses process-wide managed allocation. The existing Rust meter counts
requested bytes including full reallocation sizes. Instrumentation is
absent from CPU runs. Neither counter measures retained memory.

| Bytes per exchange | Small GET | 32 unused fields | 4 KiB value | Chunked echo |
|---|---:|---:|---:|---:|
| C# | 521 → 288 | 4,105 → 290 | 8,785 → 287 | 1,063 → 911 |
| Rust compatibility | 740 → 496 | 7,236 → 530 | 21,161 → 4,599 | 1,233 → 974 |

Blood has a separate native [parser probe](blood_alloc.py). It counts
start-line parsing, field processing and authority transfer, excluding TCP,
line collection, body and writer. The checksums include the number of
published fields, so the expected count changes with projection.

| Native Blood | [Before](before.json) | [First selection](initial/blood.json) | [Final](after.json) |
|---|---:|---:|---:|
| Small GET | 7 allocs / 616 B | 4 / 288 B | 3 / 216 B |
| Skip 32 | 75 / 10,376 B | 4 / 288 B | 3 / 216 B |
| Keep 32 values | 75 / 10,376 B | 72 / 6,208 B | 39 / 5,112 B |

[Earlier trials](initial/) preserve the first Blood layout with duplicated
name and path storage and the first Rattle implementation with per-byte
pushes. The latter used more CPU in all six wide-field pairs. The final
reader reduced requested bytes in that case from about 16,856 to 4,599.

## Method and replay

Use a separate checkout for the baseline. From the candidate root on
Linux, choose available CPU numbers for the affinity runs. One TCP lane
uses 64 sequential exchanges per connection. Each sample starts a fresh
process, warms 1,024 requests, then measures 4,096. The builds alternate
order for six pairs. Timing includes connection setup, response writing,
body consumption and closure. Process CPU excludes the driver. Latency
includes the driver's checks and scheduling. The driver checks status,
Date, length, payload, trailer observation, close placement and EOF.
Non-Date response signatures must agree. Memory is a process snapshot
from smaps_rollup. Private dirty pages include runtime and mapping effects.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
base=../wirelab-once-base
p=bench/representations/once
out=$(mktemp -d)
bash "$p/build.sh" "$base" "$out/before"
bash "$p/build.sh" . "$out/after"
for lang in csharp blood rust; do
  python -m bench.representations.once.run "$out/before" "$out/after" --rounds 64 --engines "$lang" > "$out/$lang.csv"
  taskset -c 4 python -m bench.representations.once.run "$out/before" "$out/after" --rounds 64 --engines "$lang" > "$out/pinned-$lang.csv"
done
python -m bench.representations.once.selected "$base" "$out/selected" > "$out/selected.csv"
python -m bench.representations.once.alloc "$base" "$out" > "$out/alloc.csv"
python "$p/blood_alloc.py" "$base" "$out/before.json"
python "$p/blood_alloc.py" . "$out/after.json" --projected
for case in small many; do
  taskset -c 2 python -m bench.representations.once.run "$out/before" "$out/after" --engines blood --cases "$case" --rounds 512 > "$out/blood-$case.csv"
done
python "$p/report.py"  # summarize the checked-in samples
```
