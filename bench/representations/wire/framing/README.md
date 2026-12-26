# Which part of request framing costs CPU?

At [95e1c67](https://github.com/davidfowl/wirelab/commit/95e1c67),
[PayloadAvailable](../../../../src/csharp/Server.cs#L384-L416)
checks every request chunk-size byte for hexadecimal syntax, then calls
Chunk. The latter parses the prefix with Utf8Parser and checks extensions
for the response reader too. The request policy rejects all extensions.

## Can a request skip the first scan?

The [probe](Probe.cs) calls the actual Chunk with the request guard
extracted by [run.py](run.py). The alternatives use the same input
memory. SearchChunk replaces just the guard with a SearchValues test.
OnceChunk uses Utf8Parser's consumed count to require full input on
success. On failure, empty input or any non-hex byte means 400. A
well-formed overflow still means 413. This keeps a second syntax scan
on the exceptional path. Leave the response extension policy alone.

Median process ns per call from [first](first.csv) / [repeat](repeat.csv).
All timed size reads allocated zero managed bytes.

| Chunk-size line | Request gate and Chunk | Search and Chunk | Parse once |
|---|---:|---:|---:|
| 0 | 36.09 / 41.75 | 44.29 / 45.60 | 23.47 / 25.61 |
| 3 | 38.49 / 36.04 | 49.39 / 47.17 | 28.25 / 29.00 |
| 1000 | 46.32 / 44.05 | 55.04 / 58.96 | 27.95 / 26.27 |
| 1000000 | 66.59 / 63.79 | 73.16 / 70.73 | 38.54 / 34.43 |
| 8,191 zeroes then 6 | 38,439 / 34,777 | 22,677 / 24,089 | 20,385 / 20,433 |

For 4 KiB chunks the single conversion won all 24 comparisons. For
three bytes it won 21 of 24. The search-only change helped padded
sizes and lost on short ones. [FullOpts sizes](sizes.csv) give 310 B
for the request wrapper and 563 B for the shared Chunk. OnceChunk
compiled to 393 B and calls Utf8Parser directly. A separate request path
would still need the general response parser.

**Pursue a request-only reader.** Before adopting it, verify the compiled
chunk and EOF proof connections, rerun the full public
[chunk cases](../../../../tests/library/csharp/ChunkLineChecks.cs)
and compare real checked chunked uploads. The probe checks the documented
grammar and length examples from those tests outside the timed loop.
It excludes the line reader, metadata charge, body allowance, transport
and trailers. No production code changed.

## Can the root target share one literal?

[ParseRequestLine](../../../../src/csharp/Server.cs#L575-L605)
already returns shared method strings for common verbs. It decodes
every target. The trial keeps all delimiter, method, target and version
checks and substitutes a literal for exactly the single slash. All other
targets still get independent strings. Arbitrary targets are never interned.

| Request | Original ns | Root trial ns | Allocated B |
|---|---:|---:|---:|
| GET / | 240 / 223 | 140 / 117 | 24 → 0 |
| POST /echo | 295 / 559 | 320 / 483 | 32 → 32 |
| GET /abc?q=1 | 204 / 217 | 239 / 214 | 40 → 40 |

The root shortcut won 24 of 24 paired samples. For the other paths
the CPU direction reversed and results varied substantially. The trial
grew from 1,201 to 1,253 bytes. Compare route distributions and generated
code at the real caller before adding the comparison to every target.

## Repeat

The disposable build adds a partial Wire to the Release library and sets
its output type to executable. The driver uses a delegate per operation,
with the same loop and checked checksum for each version. For each input,
rotate positions over 12 rounds and reverse direction halfway through.
Record process CPU in 100 ns ticks and allocated bytes on the calling
thread. Two fresh processes share a build. Startup, warmup, JIT capture
and example checks are excluded. No requests over sockets. Use an
available CPU without competing measurements.

```sh
source env.sh
out=$(mktemp -d)
m=bench.representations.wire.framing
export DOTNET_PROCESSOR_COUNT=1
python -B -m "$m.run" "$out" build
taskset -c 4 python -B -m "$m.run" "$out"
python -B -m "$m.report" "$out"
```
