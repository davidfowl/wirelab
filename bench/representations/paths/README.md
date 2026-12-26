# Select initial headers by exact path

[Experiment #251](https://github.com/davidfowl/wirelab/issues/251) ·
[Global selection and ownership](../once/README.md)

One listener can serve a small GET that needs no initial fields and an
echo operation that needs every occurrence of X-Trace. Build the selection
before listening. On each request the parser resolves the path once before
capturing fields. The handler sees the corresponding selection after the
usual protocol checks. A new request on the same connection starts from
the original table.

## Using the API

**C#**

```csharp
var headers = HeaderProjection.None
    .ForPath("/echo", HeaderProjection.Select("X-Trace"))
    .ForPath("/items", HeaderProjection.Select("Accept", "If-None-Match"));
await HttpServer.ListenProjectedAsync(options, headers, Handle);
```

Inside Handle, enumerate `request.Values("X-Trace")` on `/echo`.
An undeclared name throws. Registration builds an immutable list. Listening
binds each entry to the corresponding checked view in an ordinal dictionary.
The bound handlers share one request body budget. A retained request keeps
only its selection. Hosts calling ServeProjectedConnectionAsync bind the
table once per call.

**Blood**

```blood
let .Some(app) = wire.project_paths(App {}, [
    wire.PathHeader { path: "/echo", header: "X-Trace" },
    wire.PathHeader { path: "/items", header: "Accept" },
]) else { return 2 }
wire.listen(options, app)?
```

Blood supports one name per registered path, with no initial fields on a
miss. Use `req.selected.name` to check the registered spelling. A declared
but missing header has a name and zero values. Check `req.selected.len()`
before calling `req.selected.value(i)`. These slices borrow the exchange.
The parser scans the startup list once per head and borrows the selected
name for the whole section. This suits small tables. Registration checks
duplicates pairwise.

**Rattle**

```rust
let headers = HeaderSelection::none()
    .for_path("/echo", &["X-Trace"])?
    .for_path("/items", &["Accept", "If-None-Match"])?;
server.serve_selected(&headers, handle)
```

Handle the Result from `request.values("X-Trace")` on `/echo`. An undeclared
name returns an error. The parser binary searches a sorted vector of paths
and passes the same borrowed selection to the checked view. The request
owns the selected values.

## Matching and safety

* Paths start with a slash and exclude queries. Matching uses the parsed
  path exactly. `/echo?q` matches `/echo`. Case, trailing slashes and
  percent escapes remain significant. There is no wildcard or prefix match.
  Duplicate paths and invalid names fail registration.
* Selection applies to all methods and authorities for that path. It does
  not authorize a request or choose an endpoint. The application still
  dispatches on the parsed request. Declare all fields it needs, including
  access checks. C# and Rattle path entries **replace** the fallback.
  Repeat any required fallback fields in each entry. Use the full handler
  for forwarding or dynamic policy.
* The parser still validates and counts every field. Framing, authority,
  admission and connection handling stay with the protocol. Selected
  duplicates keep their order. Trailers remain separate and complete.
  Keep global selection when every operation needs the same fields.

## Measurement

The [builder](build.py) copies the examples into disposable directories.
Both handlers require two ordered values on POST /echo and observe the
same chunked body and trailer. The baseline selects X-Trace globally.
The candidate selects it only on /echo. The shipped examples need no
initial fields and remain unchanged.

[Driver](run.py) uses the [checked loopback harness](../once/run.py).
Each fresh server handles 1,024 warmup and 4,096 measured requests,
64 per connection. Six pairs alternate order and rotate workloads. One
CPU runs the client and server. CPU time counts all threads in the server
process. RSS and private dirty pages are snapshots after each sample.
Latency includes client checks and scheduling. Response status, Date,
length, body, trailer observation, close placement, EOF and matching
non-Date signatures are checked. This measures one lane on a shared Linux
host, with other compilation work on separate CPUs. It does not establish
capacity under load or performance with large path tables.

* Small GET sends only Host. The many and wide GETs add 32 X-Trace
  occurrences or a single 4,096-byte value. All three target /.
* Echo sends two occurrences with different name casing. Both builds must
  read and compare the values for the response to succeed.
* [Allocation counters](alloc.py) run separately for .NET and rustc over
  complete exchanges. [Blood's native probe](blood_alloc.py) counts only
  request-line processing, fields and authority for the 32-field GET.
  Allocation volume and resident bytes measure different things.

## Replay

Use a second checkout at [170cfff](https://github.com/davidfowl/wirelab/commit/170cfffb004542e0f42adb0dfd8f7872719048c1).
Run from the candidate root with an available CPU number.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
base=../wirelab-once
out=$(mktemp -d)
python -B -m bench.representations.paths.build "$base" "$out"
for engine in csharp blood rust; do
  taskset -c 4 python -B -m bench.representations.paths.run "$out/before" "$out/after" --rounds 64 --engines "$engine" > "$out/$engine.csv"
done
taskset -c 4 python -B -m bench.representations.paths.alloc "$base" "$out" > "$out/alloc.csv"
python -B -m bench.representations.paths.blood_alloc "$base" "$out"
```

To time native Rattle, add the following commands. The builder adds an O3
timing target in a disposable directory. The production proof targets stay
intact. A native timing build provides **no proof verdict**. Both copies
take the body with std::mem::take, since native Rattle rejects moving one
field out of a struct with private fields in the older example.

```sh
python -B -m bench.representations.paths.build "$base" "$out" --native
python -B -m bench.representations.paths.check "$out" csharp blood rust native
taskset -c 4 python -B -m bench.representations.paths.run "$out/before" "$out/after" --rounds 64 --engines native > "$out/native.csv"
```

The [pipeline check](check.py) alternates GET with POST on one connection,
including a query, a wrong value that must yield 400 and a subsequent
successful echo. Run it against both builds before interpreting samples.

## Results

Linux x64, .NET 11.0.101 Release, Blood 0.0.19, pinned native Rattle O3,
and a separate rustc 1.100.1 -O compatibility build. The arrows compare
global with per-path selection. CPU and RSS show medians for each build.
Paired CPU shows the median of the six individual percentage changes.
Lower CPU counts pairs where per-path selection used less CPU.

| Engine | Request | CPU µs per exchange | Paired CPU | Lower CPU | RSS KiB |
|---|---|---:|---:|---:|---:|
| [C#](csharp.csv) | Small | 59.18 → 62.48 | +4.2% | 2/6 | 51,014 → 51,350 |
| [C#](csharp.csv) | 32 fields | 94.80 → 64.73 | -25.1% | 6/6 | 62,698 → 51,222 |
| [C#](csharp.csv) | 4 KiB | 65.81 → 65.47 | +4.0% | 2/6 | 66,016 → 51,278 |
| [C#](csharp.csv) | Echo | 72.23 → 72.38 | -2.9% | 3/6 | 54,966 → 55,300 |
| [Blood](blood.csv) | Small | 11.42 → 9.51 | -22.5% | 4/6 | 2,244 → 2,248 |
| [Blood](blood.csv) | 32 fields | 17.66 → 14.15 | -4.0% | 4/6 | 2,364 → 2,280 |
| [Blood](blood.csv) | 4 KiB | 13.94 → 16.84 | +14.4% | 1/6 | 2,448 → 2,344 |
| [Blood](blood.csv) | Echo | 13.92 → 14.09 | +2.4% | 3/6 | 2,328 → 2,332 |
| [Rattle O3](native.csv) | Small | 8.35 → 9.08 | +9.5% | 1/6 | 1,244 → 1,256 |
| [Rattle O3](native.csv) | 32 fields | 15.61 → 13.34 | -15.8% | 5/6 | 1,374 → 1,256 |
| [Rattle O3](native.csv) | 4 KiB | 20.08 → 18.69 | -6.5% | 6/6 | 1,338 → 1,322 |
| [Rattle O3](native.csv) | Echo | 10.39 → 10.80 | -0.4% | 3/6 | 1,244 → 1,256 |
| [Rust compatibility](rust.csv) | Small | 7.21 → 8.40 | +14.4% | 2/6 | 1,536 → 1,538 |
| [Rust compatibility](rust.csv) | 32 fields | 18.16 → 14.71 | -21.2% | 5/6 | 1,836 → 1,572 |
| [Rust compatibility](rust.csv) | 4 KiB | 17.55 → 16.12 | -6.7% | 3/6 | 1,632 → 1,634 |
| [Rust compatibility](rust.csv) | Echo | 11.90 → 11.97 | -1.3% | 3/6 | 1,534 → 1,540 |

**Where the design helps.** The GET with 32 unneeded values reduced RSS
in all six pairs for each native server. The [allocation pass](alloc.csv)
shows C# falling from about 2,615 to 287 bytes per exchange and rustc
from 4,191 to 530. The [Blood parser](before.json) went from 39 allocations
and 5,112 bytes to [3 allocations and 216 bytes](after.json). Its checksum
includes 32 fewer fields. Echo allocations stayed about 1,030 bytes on
.NET and 1,183 on rustc. Selecting a path cannot save the cost of values
the handler actually consumes.

**Startup costs.** The [first C# trial](initial/frozen.csv) used immutable
and frozen dictionaries for registration and lookup. Its small GET added
1,978 KiB of process RSS. The [simpler binding](initial/csharp.csv) added
262 KiB in the first repeat and 336 KiB in the table above. This includes
JIT and runtime costs. These observations do not predict the crossover
point for a large routing table.

**Where timing is uncertain.** Repeating with 512 rounds per sample
(32,768 exchanges, same six pairs) changed the [native Rattle small GET](native-small.csv)
from +9.5% to −8.7% paired CPU. The Blood wide GET went from −10.5% in the
[initial run](initial/blood.csv) to +14.4% above. The [longer run](blood-wide.csv)
still cost 7.0% more paired CPU and used 104 KiB less RSS. Its paired p99
rose 25.5%. Keep the global API when paths have the same needs. Measure
your field mix before assuming a CPU win. To reproduce the longer runs,
use `--rounds 512 --engines native --cases small` and
`--rounds 512 --engines blood --cases wide`.
