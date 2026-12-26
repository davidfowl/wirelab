# Share the exact root target

[Issue #315](https://github.com/davidfowl/wirelab/issues/315) follows the
[request framing trial](../../wire/framing/) on
[b0d40b83](https://github.com/davidfowl/wirelab/tree/b0d40b83).
The request-line parser now reuses the literal "/" for that one raw
target. It still checks the delimiters, method, visible target bytes,
fragment exclusion and version. All other targets take the ordinary
decoding path. Routing and authority checks stay in the caller.

The [probe](../../wire/framing/run.py) builds a copy of the shipping parser
alongside the control that decodes every target. For earlier checkouts
it generates the literal variant instead. Both versions run in one .NET 11
Release assembly, without tiering, on CPU 1 of a shared AMD EPYC 9V74 host.
SDK 11.0.101, runtime 11.0.1. Each of two processes runs 12 paired rounds
per case, 131,072 calls per measurement. Here are the median within-pair
process CPU changes and managed allocation per parse. A win means the
literal version used less CPU.

| Input | [First](first.csv) | [Repeat](repeat.csv) | Wins | Bytes |
|---|---:|---:|---:|---:|
| GET / | −41.3% | −29.2% | 20/24 | 24 → 0 |
| POST /echo | +4.1% | +1.0% | 8/24 | 32 → 32 |
| GET /abc?q=1 | +1.4% | −8.5% | 12/24 | 40 → 40 |

The [compiled parser](sizes.csv) grew by 52 bytes. Only a raw root GET
in this set avoided a string. Other cases still pay for the comparison.
The CPU measurements exclude socket input, routing, dispatch and output.
The full data also contain the framing driver's unchanged chunk experiments.

[EndpointChecks](../../../../tests/library/csharp/EndpointChecks.cs) retains
a pipeline of four raw targets through connection teardown, with single-byte
and buffered reads. The check for reference reuse on the two exact roots
failed against the original library. The two other targets route to the same
path while retaining their query or absolute spelling. The assertion checks
an implementation choice. Callers should still compare strings by value.

Run from the repository root with an available CPU and a fresh directory.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
out=$(mktemp -d)
m=bench.representations.wire.framing
python -B -m "$m.run" "$out" build
taskset -c 1 python -B -m "$m.run" "$out"
python -B -m "$m.report" "$out"
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll field-names
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll request-line
```

Keep the [existing status formatter](../../../../src/csharp/ResponseBuffer.cs).
The [isolated 200 prefix trial](../../wire/writer/) measured a saving
in the formatter. The [earlier checked loopback study](../../../dotnet/status_prefix/)
found no matching allocation reduction and higher median CPU on small
responses. The literal trial also needs a different compiled writer proof.
