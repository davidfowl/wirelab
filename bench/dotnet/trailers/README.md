[BenchmarkDotNet](../README.md) / Response trailers

# How much does writing a Trailer field cost?

A handler returns a prepared three-byte response. The [benchmark](../TrailerBenchmarks.cs) checks each of 64 exchanges, including the entire announcement, chunk framing, repeated fields and connection close. It includes the cost of parsing the request. It excludes handler construction, network I/O and asynchronous suspension.

Both runs gave the same managed bytes per request. The time columns show median elapsed microseconds per request, always listed as old → new. We reversed launch order for the second pair.

| Workload | Old B | New B | Saved B | Old ran first (µs) | New ran first (µs) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `none` | 536 | 536 | 0 | 3.28 → 1.55 | 1.70 → 1.62 |
| `one` | 848 | 536 | 312 | 1.99 → 2.48 | 3.21 → 1.85 |
| `mixed` | 1,568 | 536 | 1,032 | 3.23 → 2.51 | 2.97 → 2.54 |
| `omitted` | 1,416 | 384 | 1,032 | 2.69 → 1.90 | 2.84 → 2.53 |
| `distinct-32` | 4,312 | 536 | 3,776 | 9.58 → 5.43 | 5.25 → 4.46 |
| `long-name` | 17,264 | 536 | 16,728 | 14.68 → 3.07 | 11.24 → 3.92 |

The four emitted cases match the allocation of `none`, a GET with the same trailer offer. The 4 KiB name previously grew a UTF-16 builder and required a second copy for the completed string. The new writer appends directly to the pooled byte buffer. The fixed-size hash scratch space is on the stack. The handler still owns strings. A pool miss or a different application can allocate more.

The six `mixed` fields include repeated names with different casing. Digest values are opaque test data. The `omitted` request skips the Connection and TE fields, reducing its input cost. It still validates the same six handler fields. The one-name timing changed direction and the control varied substantially. These short jobs on a shared host cannot establish a throughput or CPU improvement.

## Reproduce

Use the harness at a506c3f for both libraries. From the repository root, run the following with SDK 11.0.101 and runtime 11.0.1. Use a separate artifact directory for each launch and repeat in reverse order. The recorded runs used normal scheduling priority.

```sh
source env.sh
base=$(mktemp -d)
git archive a40e526 src/csharp | tar -x -C "$base"
cd bench/dotnet
for project in "$base/src/csharp/Http11" "$PWD/../../src/csharp/Http11"
do
  dotnet build -c Release -t:Rebuild -p:Http11Project="$project/Http11.csproj"
  cmp "$project/bin/Release/net11.0/Http11.dll" bin/Release/net11.0/Http11.dll
  dotnet bin/Release/net11.0/Http11.Benchmarks.dll --filter '*TrailerBenchmarks*' \
    --inProcess --warmupCount 3 --iterationCount 5 --iterationTime 150 \
    --exporters json --artifacts "$(mktemp -d)"
done
```

Reports in launch order are [a40e526](a40e526.json), [a506c3f](a506c3f.json), [a506c3f repeat](a506c3f-repeat.json) and [a40e526 repeat](a40e526-repeat.json).
