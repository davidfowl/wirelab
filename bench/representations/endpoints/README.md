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
