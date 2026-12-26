# Dispatch and admit from one endpoint plan

[Issue #258](https://github.com/davidfowl/wirelab/issues/258) ·
[Architecture](../../../docs/ARCHITECTURE.md#endpoint-plans-and-shared-admission) ·
[Charging rule](../../../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit)

The three runnable consumers expose the same endpoints. See [C#](Routes.cs),
[Blood](blood/main.blood) and [Rattle](routes.rs) for complete registration
and handler signatures. They use the public library independently of the
conformance fixtures. The server owns the protocol, the application owns
the workload declarations.

* GET / returns a fixed greeting. It needs no initial fields and permits
  zero decoded body bytes.
* POST /echo accepts up to 4 KiB. It checks two ordered X-Trace values,
  returns the decoded body and reports an X-Note trailer separately.
* POST /upload drains up to 6 KiB using a streaming cursor and allows
  only one active upload. The decoder can override the handler response
  on a failed drain.

Register an exact method and path once, before serving. To apply policy
on multiple methods, register each one. Duplicate keys fail registration.
Use an explicit list of all fields needed for application decisions. A
handler can read only selected initial values. The protocol still processes
every field. Blood selects one name and dispatches on the registered enum
value, with no second comparison of the request path. Implement the
stream callback when registering a streaming route. The default in Blood
fails closed with 500.

## What the checks exercise

[check.py](check.py) holds real HTTP requests after 100 Continue. Both
servers allow 8 KiB per request and 8 KiB of buffered input across
connections. In the baseline one chunked echo reserves all 8 KiB. The
endpoint version admits two, then refuses one more buffered byte. A GET
and one streaming upload can proceed while both reservations are held.
A second streaming upload cannot. Four one-byte buffered requests fill
the plan's four active permits even with ample bytes left. The check also
exercises alternate methods and body modes on one connection, exact byte
limits, a chunk crossing the bound, unregistered uploads, interrupted input
and a second full admission cycle to check refunds.

## Replay

Use a second checkout of [8e8daed](https://github.com/davidfowl/wirelab/tree/8e8daed)
as the baseline. Run from the candidate on Linux. Choose an available CPU.
The second build command compiles separate native Rattle O3 timing binaries
in disposable trees. This supplies no proof verdict and leaves the
production targets intact. The rustc binaries serve as compatibility checks.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
base=../baseline
out=$(mktemp -d)
python -B -m bench.representations.endpoints.build "$base" "$out"
python -B -m bench.representations.endpoints.build "$base" "$out" --native
python -B -m bench.representations.endpoints.check "$out" csharp blood native rust
python -B -m bench.representations.paths.check "$out" csharp blood native rust
for engine in csharp blood native; do
  taskset -c 4 python -B -m bench.representations.paths.run "$out/before" "$out/after" --rounds 64 --engines "$engine" > "$out/$engine.csv"
done
```

## What changed in the measurements

Each number below compares path-only projection with an endpoint plan
that also enforces concurrency limits. Both read two ordered fields on
the chunked echo, check the same trailer and send the same body. The
GET requests do not consume initial fields. Many adds 32 unused values
and Wide adds a single unused 4 KiB value. This comparison measures
the cost of combining policies, including the shared request permit.
It cannot isolate the cost of the lookup alone.

Linux x64, .NET 11.0.101 Release, Blood 0.0.19 and the pinned native
Rattle O3 build. The baseline used f627711, identical to 8e8daed for
the server and example sources. Each fresh process warmed up with 1,024
requests, then served 4,096 measured requests, 64 per connection. Six
pairs alternated order on one shared CPU. The [loopback harness](../once/run.py)
checks response bytes, lengths, Date, trailer observation and closure.
The client participates in latency but only the server contributes to
CPU time. RSS is a process snapshot after the run, including runtime
and code pages. It does not measure allocated bytes per request.

CPU and RSS columns show the median for each build. Paired CPU is the
median of the six within-pair percentage changes, which can have a
different sign from the change between medians.

| Server | Request | CPU µs per exchange | Paired CPU | RSS KiB |
|---|---|---:|---:|---:|
| [C#](csharp.csv) | Small | 57.32 → 63.44 | +10.6% | 51,316 → 51,344 |
| [C#](csharp.csv) | Many | 69.60 → 80.72 | +9.4% | 51,276 → 51,292 |
| [C#](csharp.csv) | Wide | 69.87 → 58.15 | -15.4% | 51,344 → 51,232 |
| [C#](csharp.csv) | Echo | 68.10 → 72.21 | -0.9% | 55,394 → 55,380 |
| [Blood](blood.csv) | Small | 9.33 → 9.02 | -9.5% | 2,248 → 2,272 |
| [Blood](blood.csv) | Many | 13.27 → 12.36 | +2.9% | 2,280 → 2,300 |
| [Blood](blood.csv) | Wide | 17.90 → 15.92 | -0.2% | 2,344 → 2,368 |
| [Blood](blood.csv) | Echo | 10.34 → 10.92 | +2.7% | 2,332 → 2,344 |
| [Native Rattle](native.csv) | Small | 8.72 → 9.68 | +1.8% | 1,256 → 1,268 |
| [Native Rattle](native.csv) | Many | 14.25 → 14.57 | -0.6% | 1,260 → 1,268 |
| [Native Rattle](native.csv) | Wide | 17.92 → 19.24 | +24.3% | 1,324 → 1,330 |
| [Native Rattle](native.csv) | Echo | 9.03 → 10.52 | +0.7% | 1,260 → 1,272 |

The repeatable improvement is **admission capacity for a known workload**.
Two 4 KiB chunked reservations fit where one 8 KiB reservation fit.
The socket check also holds a chunked request and a 4,095-byte fixed
request on the same route. Exactly one more byte fits. The streaming
endpoint still consumes a concurrency permit even with zero byte credit.
This experiment makes no throughput or fairness guarantee.

CPU varied on the shared host. Repeating three cases with 32,768 requests
per sample changed [C# Small](csharp-small.csv) from +10.6% to +3.6%
(paired p99 still +10.8%), [Blood Many](blood-many.csv) from +2.9% to
−3.1% and [Rattle Wide](native-wide.csv) from +24.3% to −3.4%.
The longer runs used the command above with `--rounds 512` and
`--cases small`, `--cases many` or `--cases wide`, respectively.
Use the simpler projection API for applications that already dispatch
their own requests and have identical body and concurrency policies.
Measure mixed workloads and larger tables before choosing a lookup strategy.
