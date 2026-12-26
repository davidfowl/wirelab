[Performance experiments](README.md) / [Connection progress](../spec/CONNECTIONS.md#what-if-the-client-stops-reading)

# Can a second client run while the first stops reading?

**All seven servers answered an independent client with output still queued for the slow reader.** In each of 32 pressure trials we observed at least 3,792,896 bytes in the slow connection's server-side TCP send queue at both ends of the measurement. The queue size was unchanged between the two samples in every trial. All pipelines drained in order when reading resumed.

The [six-reader follow-up](occupancy) adds two paced request streams, closes the paused connections without draining and checks eight live replacements.

## What did the other client pay?

The table shows medians across four pairs per configuration. Read each arrow as **no slow client → one paused reader**. CPU includes all threads of the server process. Probe p99 is the median of the four run-level 99th percentiles. RSS is process resident memory sampled at the end of the probe interval, before the slow connection drains. The last column is the lowest observed TCP send queue size across the eight pressure samples per configuration. Those kernel buffers are outside process RSS.

| Server | CPU µs/req | Probe p99 µs | RSS MiB | Minimum queued B |
| --- | ---: | ---: | ---: | ---: |
| Kestrel | 555.74 → 985.89 | 3,427.28 → 7,882.33 | 68.96 → 71.16 | 3,801,088 |
| Go | 347.63 → 547.09 | 4,218.22 → 5,664.99 | 11.11 → 11.36 | 3,801,742 |
| Node | 307.66 → 347.23 | 3,068.10 → 2,451.90 | 47.39 → 45.66 | 3,792,896 |
| nginx | 59.70 → 40.61 | 926.03 → 1,223.38 | 1.97 → 2.03 | 3,793,141 |
| C# | 347.03 → 598.69 | 2,769.70 → 4,056.22 | 35.15 → 35.56 | 3,801,168 |
| Blood | 78.30 → 53.41 | 4,321.58 → 1,059.30 | 2.80 → 3.81 | 3,801,088 |
| Rattle | 53.49 → 61.90 | 1,119.83 → 1,867.13 | 1.77 → 2.27 | 3,801,168 |
| C# inline | 169.48 → 182.18 | 2,326.75 → 2,015.01 | 36.01 → 35.94 | 3,792,976 |

[Raw measurements](pressure.csv) contain 32,768 timed requests. CPU varied widely. For example, with a paused reader the default .NET process used 191–1,203 µs per request and the inline configuration used 103–287. Several medians improve with an extra client. No improvement from slowing a reader follows from these short runs. A [separate experiment](csharp/DISPATCH.md) found that a blocking callback can stall other clients with inline completions. The library default is unchanged.

## What the experiment holds constant

* The [comparison stores](../comparison/boundary) serve the same keys. A new process stores a 512 KiB binary value and a three-byte marker. Each trial warms up with 256 marker requests. The pressure arm pipelines 16 alternating pairs of large and marker GETs. Its client requests a 16 KiB receive buffer before connecting and stops reading after the first response head and one byte.
* Both configurations wait 100 ms before timing. Eight successive probe connections each send 64 sequential marker GETs. Timing includes setup of each connection, loopback transport and client validation. Server CPU excludes the client process. It can include outstanding work from the slow connection.
* Linux /proc/net/tcp identifies the established connection by both endpoints. The [driver](pressure.py) rejects a missing connection or an empty send queue at either sample. Two observations cannot establish continuous blockage or identify a particular suspended write.
* After timing, the reader checks the remaining bytes, each marker, message order and EOF. A final connection completes 64 probes. The separate [bounded profile](../conformance#output-pressure-adapter) tests disconnection and recovery at capacity.
* Each pair alternates which configuration runs first. Server order rotates each round. The machine was shared Linux with a four-CPU quota. The project store sources are at [81e6a02](https://github.com/davidfowl/wirelab/commit/81e6a02). Comparisons used Kestrel on .NET 11.0.1, Go 1.27.5, Node v24.22.3 and nginx 1.31.12. Storage, handlers, scheduling and runtime costs differ. This experiment sets no production latency or memory budget.

## Reproduce

Use the three built [store applications](../comparison/boundary#reproduce-the-run). The driver checks that the native Rattle executable matches its verdict. From the repository root on Linux, validate the recorded file or collect a new one.

```sh
source env.sh
python -m bench.pressure --report bench/pressure.csv
out=$(mktemp -d)
python -m bench.pressure > "$out/project.csv"
python -m bench.pressure --report "$out/project.csv"
```

For all seven servers, use the pinned comparison sources and run in the same shell.

```sh
dotnet build comparison/boundary/kestrel -c Release
go build -o "$out/origin" comparison/boundary/origin.go
git submodule update --init --depth 1 -- comparison/sources/nginx
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$out/nginx"
python -m bench.pressure --go-origin "$out/origin" --nginx "$out/nginx/objs/nginx" > "$out/all.csv"
python -m bench.pressure --report "$out/all.csv"
```
