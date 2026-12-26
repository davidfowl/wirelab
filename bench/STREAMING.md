# Streaming three bytes over TCP

The [native Rattle follow-up](rattle) counts socket sends before and after gathering the slices of a chunk. The original measurements below include the earlier scalar implementation.

How much work does each process do for the same pair of HTTP/1.1 responses? [The driver](streaming.py) starts the public test application, opens a fresh connection for each pair and sends the streaming request followed by GET /ok. The [portable observer](../conformance/run.py) checks the exact bytes, second response and EOF. Every producer writes one byte, an empty segment, then two bytes. Only the framing and optional metadata vary.

| Case | Output after the response head |
| --- | --- |
| stream.fixed | Three content bytes under Content-Length |
| stream.chunked | Two payload chunks and an empty trailer section |
| stream.tail | Two payload chunks and X-End in the trailer section, with a binding three-byte producer limit |

Each row summarizes five fresh processes. Each process handles 256 warm-up pairs, then 1,024 measured pairs. We rotate the engine order. The CPU clock covers all threads of the server process, including accept, parsing, response framing and teardown. RSS is the resident set from Linux smaps_rollup at the end of the run. It includes runtime memory and shared pages. The [raw measurements](streaming.csv) also record wall time, warm RSS and the kernel's high-water mark.

| Adapter | Case | Median CPU µs per pair | CPU range µs | Median final RSS MiB |
| --- | --- | ---: | ---: | ---: |
| csharp | stream.fixed | 1020.3 | 884.5–1743.2 | 41.92 |
| csharp | stream.chunked | 1188.5 | 950.5–1472.3 | 42.05 |
| csharp | stream.tail | 1779.8 | 719.0–1948.0 | 43.58 |
| csharp-inline | stream.fixed | 1470.1 | 635.9–1853.1 | 40.74 |
| csharp-inline | stream.chunked | 716.6 | 584.9–1614.9 | 39.91 |
| csharp-inline | stream.tail | 951.7 | 755.4–2233.0 | 41.32 |
| blood | stream.fixed | 149.1 | 92.9–260.2 | 2.17 |
| blood | stream.chunked | 156.7 | 140.1–250.5 | 2.17 |
| blood | stream.tail | 210.4 | 147.9–288.4 | 2.17 |
| rattle | stream.fixed | 181.5 | 111.2–256.8 | 1.00 |
| rattle | stream.chunked | 140.5 | 133.4–199.7 | 1.03 |
| rattle | stream.tail | 223.0 | 122.8–404.3 | 1.06 |

The .NET test handler deliberately yields after the first write. The csharp-inline control removes that explicit yield. It still awaits every write and can suspend on transport I/O. Blood waits on nonblocking socket readiness. Rattle uses blocking workers and sets the socket's remaining timeout before each send.

The .NET process consumed more CPU for each of these workloads, including with the explicit yield removed. Removing the yield moved the median up for fixed framing and down for both chunked cases. The ranges overlap within .NET for every case. A claim that one scheduler handoff explains the gap would need stronger evidence. The [buffered writer regression](https://github.com/davidfowl/wirelab/issues/5) needs its own matched-build experiment.

These are short, serial loopback runs. Process CPU can exceed elapsed time when several threads run. The results include runtime startup effects that survive warm-up, work scheduling and the second response. They cannot isolate the cost of a write, measure retained payload memory or establish throughput under load.

## Reproduce

Use the [test application builds](../tests/library#streaming-responses) and run the following from the project root. The recorded Linux x86-64 environment had a four-core CPU quota, 16 GiB memory limit and .NET SDK 11.0.101. The native Rattle test executable was compared byte for byte with its verdict.

```sh
source env.sh
python -m bench.streaming --warmup 256 --pairs 1024 --trials 5 > streaming.csv
```
