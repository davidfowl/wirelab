# Can we shrink the C# response record?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Private layout change](compact.patch) ·
[Factory benchmarks](bench/)

The [store handler](../../../../comparison/boundary/csharp/Program.cs#L52-L77)
returns a new response over existing bytes for every successful GET.
Even that response carries a tag for the type of writer and a nullable
length for generated bodies. Neither field requires a separate allocation.
Removing the tag and shortening the length field together could shrink
the record by one alignment unit.

## What must still work?

| Body source | Length after a copy with a different `Body` |
| --- | --- |
| Memory | Length of the replacement |
| Text | UTF-8 byte count of the original text |
| Synchronous writer or fixed stream | Declared length, including zero |
| Open stream, duplex, early hint or handoff | Unknown |

The experiment reserves −1 for unknown. Public writers reject negative
lengths. The source object selects the writer, so changing `Body` on a
copy cannot make a producer into a memory response. Callers can keep
either record. Both must share the same headers and trailers even if
neither list existed when the copy was requested.

Kestrel [resets response headers and existing trailers](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.cs#L404-L412)
between requests. Its [header storage](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpHeaders.cs#L22-L42)
has an inline nullable length. Its [tests for clearing that value](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpResponseHeadersTests.cs#L377-L399)
expect null. That distinction prompted the unknown versus zero control
here. Reusing a WireLab public record would require changing who can
keep it. We read the Kestrel sources and tests without executing them.

## Reproduce

From the repository root on Linux x64, use SDK 11.0.101, runtime
11.0.1, Go 1.27.5 and Lean 4.19.0. The [build](build.sh) exports
[1ff991c5](https://github.com/davidfowl/wirelab/tree/1ff991c5/src/csharp)
twice and changes only the second copy. Both use runtime async and
server GC. The build compares the Release library with the input to
the ordinary Native AOT compiler and checks the diagnostic library
bytes too. Use an empty work directory and leave GC overrides unset.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=4
umask 077
ulimit -c 0
work=$(mktemp -d)
d=bench/deployment/footprint/response_size
n=bench.deployment.footprint.first_fill.writer.reconnect.frames.scratch.native
bash "$d/build.sh" "$work/pair"
taskset -c 0-3 python -B -m "$n.run" "$work/pair"
python -B -m "$n.report" "$work/pair"
bash "$d/checks/run.sh" "$work/pair"
python -B -m bench.deployment.footprint.idle.session.check "$work/pair"
python -B -m "$n.check" "$work/pair"
```

Reserve CPU 4 for the paced client and keep other benchmarks and builds
out of the timed interval. Use `python tools/netns.py` for listeners
where supported. Namespace creation was denied here, so we used the
repository's port lock on loopback. Run the [factory benchmark](bench/)
separately. Its JIT measurements cover construction only.
