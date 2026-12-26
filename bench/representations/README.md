# HTTP message storage in the three libraries

Baseline [d3f4dc5](https://github.com/davidfowl/wirelab/commit/d3f4dc56fa21f3cae1cc190a26593b74fc270428).
The tests in [#237](https://github.com/davidfowl/wirelab/issues/237),
[Blood #238](blood/README.md) and [Rattle #239](rattle/README.md)
use different workloads and allocation counters. Compare each build
with its own baseline. None measures production request throughput.

| Sample | Before | After | Unit |
|---|---:|---:|---|
| C# hosted GET, fresh empty reply, 16 per connection | 529.5 | 361 | Managed bytes/exchange |
| C# 17 request fields, reused reply, one per connection | 2,888 | 2,064 | Managed bytes/exchange |
| C# client receiving text with a charset | 1,456 | 1,272 | Managed bytes/exchange |
| Blood GET with 32 extra fields | 13,088 | 11,400 | Allocated bytes/parse |
| Blood pipeline preflight, 16 GETs | 6 | 1 | Allocations/batch |
| Rattle compatibility build, pipeline of 16 GETs | 195 | 163 | Allocations/batch |
| Rattle compatibility build, static GET | 17 | 13 | Allocations/exchange |

## Where the bytes live

* The parser owns temporary input. Handlers can keep ordered fields,
  duplicate values and completed trailers across subsequent reads.
  C# stages the first field inline, rents space for additional fields,
  publishes an exact array and clears the rental. Application-visible
  arrays stay private to the message. Blood moves authority storage and
  sizes each field from the parsed length. Neither change bypasses the
  existing authority policy.
* C# consumers can read the raw query via `request.QuerySpan` while
  using the owned target. `QueryString` remains available. The standalone
  range observer and its state compile out of the library. In Blood,
  conditional request accumulators live with the fixture that uses them.
* C# response constructors select one source kind. Initialize mutable
  fields before submission and avoid changing them during a write.
  Serialization reads counts without creating collections. Record copies
  retain their original shallow sharing behavior. Copying, comparing and
  hashing may materialize lists to preserve their identity.
* For Rattle, use `Response::static_text` for a literal and `from_string`
  to transfer an owned string. The static variant adds its media type
  on the wire. The payload and implicit field are absent from the public
  vectors. The writer accounts for the implicit field and checks framing
  before commitment. The enum also removes the dummy producer for duplex.
* Blood and Rattle clients append directly to an unpublished pipeline.
  They check request lines, cumulative size and the whole batch before
  handing bytes to the transport. Completed responses retain independent
  fields and bodies.
* Buffered bodies can outlive a handler. Streams, drains and sink downloads
  keep their existing lifetimes and completion rules. The probe's drain
  cases discard content. They cannot replace workloads needing retained bytes.

No new public packed field layout, mutable global response cache, change
to admission budgets, or relaxation of framing and field limits is needed
for these savings.

## C# reproduction

From the repository root with the baseline available in Git, run the
following. Use a separate checkout of the baseline for Blood and Rattle
as described in their reports.

```sh
source env.sh
python -B bench/representations/csharp/run.py
python -B bench/representations/csharp/run.py --cpu
python -B bench/representations/csharp/run.py --focus
dotnet build -c Release tests/library/csharp
for suite in field-names response-writer async-response pipeline client; do
    dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll "$suite"
done
```

The [probe](csharp/Probe.cs.in) builds a separate consumer of each
Http11 project on Linux x64, .NET 11.0.1, SDK 11.0.101. It uses inline
in-memory transport, tiering disabled and two logical processors visible
to .NET. Each [allocation case](csharp/allocations.csv) warms up on 64
exchanges then measures 512 on the calling thread. Batch 1 measures a
new connection each time in a warmed process. Batch 16 amortizes setup
and teardown across 16 requests. The last two cases reuse one client
and request for every exchange. Both fresh processes per build agreed.
The driver compares normalized wire checksums excluding Date, byte counts
and write counts. The library tests separately exercise fragmentation,
retention, cancellation and exact wire images. The query-twice control
uses the existing string accessor on both builds.

[CPU observations](csharp/cpu.csv) use 2,048 warmups then 65,536
exchanges per case in each of eight pairs, alternating which build runs
first. Process CPU includes the peer, output checks and garbage collection.
The [longer repeat](csharp/focus.csv) uses 262,144 exchanges and alternates
case order every other pair. All measurements were on a shared build host.

| Case | Median CPU before → after, ns | Median paired delta, ns | Lower CPU in pairs |
|---|---:|---:|---:|
| Reused empty reply | 2,450 → 2,168 | −269 | 5/8 |
| Fresh empty reply | 2,198 → 2,160 | −33 | 5/8 |
| One response field | 2,370 → 2,742 | +567 | 0/8 |
| Four request fields | 2,748 → 3,324 | +511 | 2/8 |
| 17 request fields | 5,604 → 5,259 | −171 | 7/8 |
| Three-byte chunk | 2,857 → 2,912 | −188 | 5/8 |
| Client, text | 2,483 → 2,368 | −88 | 4/8 |
| Client, text with charset | 2,664 → 2,405 | −423 | 5/8 |
| Longer repeat, fresh reply | 2,619 → 2,381 | −114 | 6/8 |
| Longer repeat, one response field | 2,699 → 2,789 | −44 | 4/8 |
| Longer repeat, four request fields | 2,913 → 3,182 | +71 | 4/8 |

The initial one-field slowdown did not repeat consistently. The four-field
case had higher medians in both runs. Check small field counts under
representative load before treating these allocation savings as a speedup.
