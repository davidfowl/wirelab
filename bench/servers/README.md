[Performance experiments](../README.md) / [HTTP/1.1 feature comparison](../../comparison/PARITY.md)

# What changes when four clients share the work?

[Compare this run with other revisions](../history/RESULTS.md) · [Save a new measurement](../history#add-a-run)

The following results use the [recorded builds](artifacts.txt) at 3f14bd89. Across 802,816 measured responses, **Blood had the highest median throughput, nginx used the least CPU per request and native Rattle had the smallest peak resident set** in both configurations. The CPU ranges of those three overlap. Blood beat nginx on throughput in three of seven corresponding single-client trials and all seven four-client trials. With four clients, Blood served 18,027 requests/s to nginx’s 13,782 and used 58.6 µs of CPU per request to nginx’s 43.4 µs. Which one wins depends on what the deployment runs out of first.

The C# application used less CPU per request than the Kestrel application at both medians. With four clients C# used about twice the CPU per request of Go. The wide ranges, shared host and different handlers limit what these numbers tell us about the libraries themselves.

## One client

7 trials per server, 2,048 warmup and 8,192 measured requests per trial. Each column gives the median across trials. Brackets show the full CPU range.

| Server | CPU µs/req [min–max] | CPU % of one core | Idle MiB | Warm MiB | Peak MiB | Req/s | p50 µs | p99 µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Kestrel | 476.0 [376.4–642.7] | 129.4 | 47.48 | 64.87 | 69.59 | 2,561 | 260.3 | 2,449.9 |
| Go | 240.9 [148.1–364.2] | 87.6 | 6.12 | 11.42 | 12.57 | 3,114 | 150.3 | 2,406.9 |
| Node | 77.9 [71.4–234.9] | 70.8 | 38.27 | 49.73 | 51.53 | 9,256 | 65.9 | 635.3 |
| nginx | 21.1 [16.4–32.1] | 33.2 | 1.94 | 1.94 | 1.94 | 15,127 | 43.1 | 339.3 |
| C# | 290.8 [151.1–560.2] | 127.5 | 28.02 | 37.57 | 44.75 | 4,283 | 153.7 | 1,394.2 |
| Blood | 29.7 [20.3–38.7] | 46.7 | 2.14 | 2.16 | 2.20 | 15,840 | 40.5 | 495.7 |
| Rattle | 29.0 [17.8–37.3] | 35.3 | 0.77 | 1.17 | 1.17 | 12,435 | 41.4 | 562.9 |

## Four clients

4 concurrent clients share the total request count.

7 trials per server, 2,048 warmup and 8,192 measured requests per trial. Each column gives the median across trials. Brackets show the full CPU range.

| Server | CPU µs/req [min–max] | CPU % of one core | Idle MiB | Warm MiB | Peak MiB | Req/s | p50 µs | p99 µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Kestrel | 330.1 [188.8–847.3] | 163.8 | 47.30 | 63.72 | 67.59 | 4,854 | 512.2 | 5,761.0 |
| Go | 116.4 [79.4–254.5] | 132.6 | 6.27 | 11.46 | 12.75 | 10,515 | 142.3 | 3,067.1 |
| Node | 173.3 [118.2–252.4] | 101.6 | 38.26 | 50.50 | 52.52 | 5,862 | 380.7 | 4,248.7 |
| nginx | 43.4 [21.0–101.1] | 59.8 | 1.96 | 1.96 | 1.96 | 13,782 | 157.6 | 2,220.9 |
| C# | 226.5 [132.3–489.6] | 149.8 | 28.03 | 37.26 | 44.25 | 5,851 | 276.6 | 4,788.7 |
| Blood | 58.6 [35.5–98.8] | 101.1 | 2.14 | 2.21 | 2.21 | 18,027 | 69.3 | 1,633.0 |
| Rattle | 72.1 [26.0–117.5] | 97.7 | 0.76 | 1.16 | 1.16 | 14,011 | 152.6 | 1,975.3 |

[Single-client samples](engines.csv) · [Four-client samples](four.csv) · [Build and runtime details](artifacts.txt) · [Wire observations](behavior.log)

## How to read the numbers

Each client process sends a GET, validates the complete response and only then sends another GET. The [driver](../library.py) opens a new connection every 64 requests. Each server starts fresh for each trial. We rotated the starting server through all seven positions. The four processes start each phase together at a barrier. Each gets a quarter of the connections. They can finish at different times.

Both runs request `/control/links`. The driver checks status, Date, two ordered Link values, the label, the length, all three body bytes and the final close. It also checks the project libraries preserve the original field lines. [nginx](../../comparison/boundary/run.py) uses a configured return and header directives in one process. [Go](../../comparison/boundary/origin.go), [Node](../../comparison/boundary/origin.mjs) and the project servers run application handlers. [Kestrel](../../comparison/boundary/kestrel/Program.cs) uses Minimal APIs and creates a byte array. [C#](../../comparison/boundary/csharp/Program.cs) writes to the destination. The [paired .NET experiment](../paired) controls more of those differences.

* CPU includes user and kernel time for the server process across all threads during the measured interval. Peak RSS includes startup, warmup and shared pages. It excludes kernel socket buffers.
* Throughput includes client validation and the four-client driver's process coordination. The latency samples include connection setup on the first request and EOF on the last. We take each trial's p99 over all its clients, then the median of the seven percentiles.
* This shared Linux machine allowed CPUs 0–4 with four CPUs of quota for the clients and server together. Queuing at the driver can limit throughput. A client waiting for a response also stops offering work during a stall. Compare the [paced traffic and recovery tests](../occupancy) before using these figures to plan capacity.

## What did the servers agree on?

At that revision all seven passed the [65 base cases](../../comparison/boundary) each. For 35 different PUTs the next GET always returned the exact stored bytes. In two of the four upload pipelines the client waited for 100 Continue. The replacement cases checked that a second GET saw the new value. The nginx WebDAV fixture cannot tell us whether the application saw a request trailer. The other six checked its presence and absence.

**The same successful GET can still expose different metadata.** With and without an offer of `TE: trailers`, the [response trailer fixture](../../comparison/boundary/sections.py) checks the next GET on the same connection. Every successor was intact.

| Configured application | With offer | Without offer |
|---|---|---|
| nginx, Go, Node | Trailer | Trailer |
| Kestrel | Fixed length | Fixed length |
| C#, Blood, native Rattle | Trailer | Fixed length |

The Kestrel handler reported its HTTP/1.1 trailer API unavailable. The three project handlers use [per-request negotiation](../../spec/TRAILERS.md#negotiating-trailer-delivery). These are observable policy and API differences. They establish no security ranking. The [historical ledger](../../evidence/CVE-TESTS.md) identifies specific mistakes and the evidence for each rule.

## Reproduce

The current project policy rejects request chunk extensions. The historical PUT comparison still expects 201 for that case ([#184](https://github.com/davidfowl/wirelab/issues/184)). Record that mismatch independently of the GET timings.

Build the [seven stores](../../comparison/boundary#reproduce-the-run) and keep the same shell with `out` set. Run on a quiet host with the ports free. The recorded native Rattle run reused build dependencies and checked the store against its verdict. The [clean bootstrap](https://github.com/davidfowl/wirelab/issues/14) is tracked separately.

```sh
python -m unittest bench.test_library
python comparison/boundary/run.py --go-origin "$out/origin" --nginx "$out/nginx/objs/nginx" --include-libraries
for lanes in 1 4
do
    python -m bench.library --go-origin "$out/origin" --nginx "$out/nginx/objs/nginx" \
        --trials 7 --lanes "$lanes" > "$out/$lanes.csv"
    python -m bench.report "$out/$lanes.csv"
done
```
