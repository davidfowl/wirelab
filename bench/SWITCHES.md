# Client CPU and memory when switching protocols

After two requests on a persistent connection, the application wants a tunnel or an upgraded protocol. How much process CPU does the client use from the first reply until the peer sees the client's last write and FIN?

## Results

Medians of seven fresh processes per row on Linux 6.18.64 x86-64. CPU is in milliseconds. Resident memory is in KiB. The two CPU intervals and the total have independent medians.

| Switch | Client | Through request | Through FIN, after request | Total CPU | RSS before | RSS after | Peak so far |
|---|---|---:|---:|---:|---:|---:|---:|
| CONNECT | Blood | 0.067 | 2.371 | 4.122 | 1,500 | 1,892 | 1,892 |
| CONNECT | Native Rattle | 0.033 | 0.192 | 0.217 | 1,152 | 1,232 | 1,232 |
| CONNECT | .NET 11 | 27.925 | 15.007 | 39.844 | 30,516 | 32,196 | 32,268 |
| Upgrade | Blood | 0.043 | 1.401 | 1.444 | 1,504 | 1,896 | 1,896 |
| Upgrade | Native Rattle | 0.042 | 0.242 | 0.283 | 1,204 | 1,256 | 1,256 |
| Upgrade | .NET 11 | 26.876 | 18.006 | 47.457 | 30,484 | 32,360 | 32,432 |

[All 42 trials](switches.csv) show the variation. Blood CONNECT ranged from 0.73 to 11.14 ms. One short first interval measured zero. Treat sub-millisecond readings with caution.

## What the peer observes

1. The [harness](switches.py) starts a client, supplies 64 binary bytes on stdin and accepts a loopback connection. It verifies the exact HEAD /1 and GET /2 requests before the first sample.
2. Start the process clock, send two 204 responses and take the second sample after receiving the exact CONNECT or Upgrade request.
3. Send a 200 or 101 and 64 binary bytes in one write. Check the client's 64 outgoing bytes followed by FIN. Take the final CPU and memory samples before closing the peer's send side.
4. Require a successful exit and the exact received payload on stdout. This check is outside the measured interval.

FIN is a common wire event. Blood and C# can finish sending before they finish consuming incoming bytes. The Rattle adapter reads the payload before closing its send side. Work after FIN can therefore differ. The process clock includes user and kernel CPU across client threads. RSS comes from Linux smaps_rollup and VmHWM includes startup. Neither counter measures allocations per request.

The clients include their runtime, adapter, task setup and any first-use compilation inside the window. This is especially relevant to the .NET 11.0.1 runtime (SDK 11.0.101). The native Rattle build reused cached dependencies. This small experiment cannot rank steady-state throughput or server efficiency. For server comparisons see [the seven-server study](LIBRARY.md).

## Reproduce

Build the [three client probes](../tests/library#public-client-handoff) and run from the repository root on Linux. The script rotates client order and alternates which operation runs first. It prints binary hashes on stderr.

```sh
python -m bench.switches --trials 7 > /tmp/http11-switches.csv
```
