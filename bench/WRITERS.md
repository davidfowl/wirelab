[Performance experiments](README.md) / [Response framing](../spec/OUTBOUND.md)

# What does it cost to write the body?

There are two costs to distinguish. A handler might allocate an array just to hand it to the server. The server might then copy those bytes into its own buffer before sending them. A single socket write can still involve both copies.

## Where the bytes go

| Library | Generate the body | After validation |
| --- | --- | --- |
| [C#](../src/csharp/Http11#writing-a-response) | `HttpResponse.Write` fills an exact-size span in the final buffer. `Text` encodes UTF-8 there. | The first write includes the head and generated content. Negotiated trailers take a second write. Existing large memory can still go straight to the transport. |
| [Blood](../src/blood) | Append to `res.body` in the handler. | Small fixed bodies share the header buffer when they fit. Larger fixed bodies use vectored I/O. The chunked path still copies the content. |
| [Rattle](../src/rattle#writing-a-response) | Write to `response.body`, move a vector, or pass an owned UTF-8 string to `Response::from_string`. | Send the original body slice between the head and optional trailers. Header validation avoids a temporary lowercase string per field. |

These buffered APIs hold complete representations. [All three libraries can stream output](STREAMING.md). See also the [.NET async write experiment](#what-does-async-writing-cost). The OS may also copy the data. See the [partial write proof and its limits](../spec/OUTBOUND.md#who-owns-the-body-during-a-write).

## Allocation inside .NET 11

The [probe](csharp/BodyProbe.cs) changes the fill byte every request and checks every response byte. The reused array belongs to one serial connection. The callback gets a cleared span whose lifetime ends when it returns. The handler, reader and writer all complete on the measuring thread.

| Payload | Handler storage | Managed bytes/request | Transport writes/request |
| ---: | --- | ---: | ---: |
| 3 B | New array | 871 | 1 |
| 3 B | Reused array | 839 | 1 |
| 3 B | Writer | 839 | 1 |
| 64 KiB | New array | 66,399 | 2 |
| 64 KiB | Reused array | 839 | 2 |
| 64 KiB | Writer | 839 | 1 |

[Raw counters](csharp/bodies.csv) cover 8,192 requests per case after 2,048 warmups. The writer saves 65,560 allocated bytes per 64 KiB response compared with allocating an array each time. Reusing a private array matches the allocation result. The remaining 839 bytes include the request and response objects. The measurements exclude pool warmup, native memory and socket I/O. A transport write here is one call to `Stream.WriteAsync`.

## What does async writing cost?

After adding [HttpResponse.Stream](../src/csharp/Http11#streaming-a-response), we ran the same .NET 11 allocation probe twice. Both runs produced identical [raw counters](csharp/async-bodies.csv). These are separate from the historical table above.

| Known size | New array | Reused array | Synchronous writer | Async writer |
| ---: | ---: | ---: | ---: | ---: |
| 3 B | 863 B | 831 B | 831 B | 951 B |
| 64 KiB | 66,391 B | 831 B | 831 B | 951 B |

Each entry is managed bytes allocated per request after warmup, rounded to the nearest byte. The async producer filled one segment directly. It cost 120 additional bytes and took two transport calls, one for the head and one for the body. The synchronous callback took one call. A shared source field in the response replaced separate text and writer references. That reduced the buffered measurements by eight bytes per request.

This probe uses a synchronously completing transport so thread allocation counts remain meaningful. It excludes suspended continuations, network latency, retained pool capacity and unknown-length chunk overhead. [Backpressure tests](../tests/library/csharp/AsyncResponseChecks.cs) force real suspension separately.

## Native servers on loopback

The [paired driver](writers.py) alternates the previous and revised executables, rotates the language order, and starts a fresh server each time. The small response is the three-byte [ordered field workload](LIBRARY.md). The C# store now uses the new callback for that route. For 64 KiB we first PUT a binary value, then measure GETs of that value. C# already has the stored array and sends it as memory. Blood and Rattle copy from the store into the response. The large test measures that application cost too.

[All 48 trials](writers.csv) cover 98,304 measured responses, with 1,024 warmup and 2,048 measured requests per process. The values below are medians of four trials on shared Linux with a four-CPU quota. CPU includes all server threads, peak RSS includes runtime and application memory, and latency includes loopback and client validation. Each connection carries 64 sequential requests. The test validates every body byte, Content-Length, Date and connection closure.

| Response | Library | CPU µs/req before → after | Peak MiB before → after | p99 µs before → after |
| --- | --- | ---: | ---: | ---: |
| 3 B | C# | 196.4 → 301.1 | 38.02 → 37.94 | 972 → 1,761 |
| 3 B | Blood | 34.3 → 35.2 | 2.15 → 2.15 | 626 → 557 |
| 3 B | Rattle | 27.2 → 30.9 | 1.01 → 1.01 | 541 → 621 |
| 64 KiB | C# | 311.4 → 259.4 | 38.02 → 38.37 | 1,476 → 1,046 |
| 64 KiB | Blood | 51.0 → 44.1 | 3.74 → 3.18 | 715 → 605 |
| 64 KiB | Rattle | 41.5 → 39.0 | 1.65 → 1.65 | 616 → 644 |

**The small C# result deserves investigation.** CPU rose in all four small-response pairs. The revised process ranged from 220 to 430 µs per request. The large C# case uses the existing memory path, so its lower median cannot be attributed to the callback. The Blood store needed less peak resident memory for 64 KiB after removing a second copy. Rattle's large-response CPU ranges overlap. These are short runs with one active connection. Throughput under load and sustained memory use remain [release questions](../docs/READINESS.md).

An earlier run overlapped compiler jobs and had large timing swings. We repeated the full set with our builds stopped. Only that repeat is tabulated. Managed allocation counts and socket measurements answer different questions.

The [matched follow-up](csharp/writer_cost) found higher CPU in three of eight short pairs. A separate test on one binary found lower CPU with inline socket completions in all 16 pairs. The library still uses the runtime defaults.

**What became of it:** later matched runs did not reproduce the rise consistently, so its cause is not known. Most of the CPU in those runs went to [handing work between .NET threads](csharp/threadpool). On Linux the server has since [stopped doing that](scale/README.md#c-after-its-own-socket-watch) ([#295](https://github.com/davidfowl/wirelab/issues/295)). In [one run of all servers](scale/README.md#all-servers-at-bd5c8d55) a small C# reply took 13.5 µs, and one nginx process took 13.2.

## Reproduce

Use the [store build instructions](../comparison/boundary#reproduce-the-run) on Linux. For the previous binaries build revision `5f8e1da` in a separate checkout. The Rattle programs used here were built by replaying the native actions from the audited Bazel graph with cached dependencies. The driver checks both executables against their verdicts.

```sh
# Set old to the earlier checkout. Run in the revised checkout after both builds.
source env.sh
baseline=$(mktemp -d)
cp "$old"/comparison/boundary/csharp/bin/Release/net11.0/{Store.dll,Store.deps.json,Store.runtimeconfig.json,Http11.dll} "$baseline/"
cp "$old/comparison/boundary/blood/store" "$baseline/blood"
cp "$old/src/rattle/bazel-bin/store" "$baseline/rattle"
cp "$old/src/rattle/bazel-bin/store.verdict" "$baseline/rattle.verdict"
dotnet build bench/csharp -c Release
DOTNET_TieredCompilation=0 dotnet bench/csharp/bin/Release/net11.0/AllocationProbe.dll --bodies
python -m bench.writers "$baseline" > "$baseline/results.csv"
python -m bench.report "$baseline/results.csv"
python -m unittest bench.test_library
```

For only the current libraries, run `python -m bench.library --body-size 65536`. Omit the size to use the three-byte ordered field workload.
