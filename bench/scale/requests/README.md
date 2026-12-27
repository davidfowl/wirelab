[Connection scale](../) · [Stores](../../../comparison/boundary/) · [Issue #294](https://github.com/davidfowl/wirelab/issues/294)

# Did the next GET return the bytes we just wrote?

**Yes, in all 4,050 measured PUT and GET pairs.** Across five shuffled
rounds we also checked 10,800 small GETs, including 3,600 on fresh
connections through EOF. All [405 trials](trials.jsonl.gz) completed.
Each trial used one client and one key. The next production question
is whether clients still make progress while other clients upload,
read slowly and disconnect. This experiment deliberately avoids
competing writers so the expected bytes are unambiguous.

## What does the comparison tell us?

Two results held in **all five rounds**, comparing each server with
both runs of four-worker nginx in the same round.

- C# and Blood used more server CPU per fresh connection and GET.
- C# also used more CPU per short GET and per reply in the 16 MiB
  chunked write and read workload.

The control matters. The same nginx build measured 63.1 and 27.0 µs
per short GET at the median. C# used more CPU with chunked than
fixed 16 MiB bodies in only three of five rounds. Profile the whole
operation before attributing that difference to chunk decoding.

### Server CPU in microseconds per HTTP response

Each row gives medians over five fresh processes or process groups.
The first three columns are GETs. For each size, F uses Content-Length
and C uses 16 KiB chunks on the PUT. CPU includes the following GET.
Divide by **two responses per pair** to reproduce these columns.

| Store | Short | 50 fields | New TCP | 64 KiB F | 64 KiB C | 1 MiB F | 1 MiB C | 16 MiB F | 16 MiB C |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nginx | 23.5 | 52.7 | 132.8 | 73.8 | 70.1 | 746.8 | 829.8 | 13820.2 | 16170.5 |
| nginx x4 | 63.1 | 59.7 | 114.7 | 75.5 | 89.8 | 1314.9 | 776.7 | 18836.3 | 17021.2 |
| nginx x4 repeat | 27.0 | 124.7 | 198.1 | 70.0 | 70.2 | 1128.7 | 1258.5 | 23472.9 | 19571.6 |
| Go | 166.6 | 178.6 | 348.7 | 1012.9 | 1114.7 | 3803.3 | 5303.0 | 44320.7 | 42134.6 |
| Node | 314.8 | 544.8 | 1086.2 | 775.6 | 1066.4 | 8767.7 | 6853.5 | 59329.7 | 68601.8 |
| Kestrel | 297.7 | 492.0 | 866.0 | 1782.4 | 1173.5 | 8912.0 | 7878.6 | 137898.2 | 165923.4 |
| C# | 235.4 | 442.5 | 1127.7 | 521.7 | 467.2 | 4813.9 | 4462.3 | 49259.0 | 109843.3 |
| Blood | 13.9 | 37.4 | 600.8 | 53.8 | 43.1 | 1044.6 | 1119.4 | 21617.6 | 16049.5 |
| Rattle | 20.2 | 34.0 | 130.8 | 61.7 | 36.7 | 422.8 | 346.2 | 20932.7 | 33146.6 |

### Where did the client spend its time?

The first two columns split a fresh connection at the point the
client is ready to write. Setup includes TCP and allocating a 64 KiB
Go reader. GET ends at clean EOF. The next two columns time a complete
16 MiB PUT and GET on an existing connection, including checking
every byte. Times are medians of trial p50s. Memory is the median
sampled peak of process proportional set size (PSS) during those trials.

| Store | Setup µs | GET µs | Fixed ms | Chunked ms | Fixed MiB | Chunked MiB |
|---|---:|---:|---:|---:|---:|---:|
| nginx | 70.4 | 101.3 | 33.0 | 51.0 | 2.7 | 2.8 |
| nginx x4 | 98.2 | 104.1 | 41.4 | 43.5 | 8.1 | 8.1 |
| nginx x4 repeat | 129.3 | 113.5 | 40.9 | 56.1 | 8.1 | 8.1 |
| Go | 101.3 | 204.4 | 91.2 | 55.1 | 106.6 | 93.4 |
| Node | 232.3 | 691.4 | 82.3 | 123.1 | 122.2 | 115.8 |
| Kestrel | 109.0 | 422.5 | 218.7 | 180.1 | 186.9 | 165.1 |
| C# | 150.0 | 414.2 | 79.6 | 162.7 | 154.9 | 133.0 |
| Blood | 243.7 | 157.6 | 50.1 | 37.2 | 51.7 | 52.0 |
| Rattle | 83.2 | 67.1 | 43.0 | 62.0 | 65.2 | 65.2 |

**These are application costs.** nginx uses DAV, a temporary store on
tmpfs and sendfile. Process PSS misses filesystem and kernel socket
memory. [Kestrel](../../../comparison/boundary/kestrel/Program.cs)
buffers and copies the upload, then hashes the value for an ETag on
GET. [C#](../../../comparison/boundary/csharp/Program.cs) copies the
request body into storage and reuses it on GET. This comparison cannot
isolate a parser, runtime or allocator.

## How could a test of successful replies miss a mistake?

Suppose a server acknowledges a second PUT but returns the first
value. Both values have the same length. [Lean](Fresh.lean) proves
that a length check accepts this example and that whole-body equality
rejects any earlier tag from warmup through operation 80. The
[driver](main.go) puts the ordinal in byte zero and changes the
remaining bytes too. [Tests](main_test.go) substitute both a previous
value and a stale final byte. Lean assumes the tag, request order and
connection identity. It does not verify TCP, the driver or any server.

Each fresh store first accepts a three-byte PUT on a separate socket
(201). One untimed operation warms the measured path. Then the client
performs one of these schedules without retries or pipelining.

- 80 GETs with Host alone or with 49 extra named fields. Both check
  the original three bytes.
- 80 fresh sockets, each with Host and Connection: close, one GET and EOF.
- 32 pairs at 64 KiB, 10 at 1 MiB or 3 at 16 MiB. Each replacement
  PUT must return 204. The next GET on that socket must return 200,
  an explicit length and the exact value. Across all trials this
  carried 5,400 MiB of measured uploads and as much readback.

The [report](report.py) also prints replies/s, operation p50 and p99,
phase medians, and PSS before warmup, at sampled peak and at the end.
With 3 to 80 observations per trial, nearest-rank **p99 is the slowest
operation**. These samples cannot establish sustained tail latency.
Wall time includes local close for churn. Server CPU sums process
clocks, including nginx workers, between releasing the driver and
observing completion. Peak uses warm, end and any intervening samples
taken about every 10 ms. **76 trials had no intervening sample.**
A brief memory spike can escape this measurement.

## Reproduce

Use the [active comparison build steps](../active/#reproduce) through
the native store build. The same [artifacts](../active/artifacts.sha256)
at e31d13b8 ran on shared Linux x86-64 with a four-CPU quota.
The driver is at 957893cc. The temporary nginx configuration allows
16 MiB uploads. For a fresh run with the same storage medium, put the
temporary store on tmpfs with enough room for the client build and data.

```sh
source env.sh
r=bench/scale/requests
python -m bench.scale.requests.report "$r/trials.jsonl.gz"
python -m unittest bench.scale.requests.test_report bench.scale.test_matrix
(cd "$r" && go test main.go wire.go main_test.go wire_test.go)
lean -DwarningAsError=true "$r/Fresh.lean"
```

After building the stores, capture and validate five rounds.

```sh
python tools/netns.py python -m bench.scale.requests.run --go-origin "$job/go-origin" --nginx "$job/nginx-build/objs/nginx" > "$job/requests.jsonl"
python -m bench.scale.requests.report "$job/requests.jsonl"
```

This host denied private network namespaces. We ran on ephemeral
IPv4 loopback ports without the namespace wrapper and concatenated
`--rounds 1` and `--start 2 --rounds 5` in order. The replay checks
the full shuffled sequence and phase accounting before aggregation.
It cannot rerun the byte comparisons from timings alone.

The [field selection comparison](../store_projection/) keeps four
clients reading one stored value. It isolates the cost of handing
unused fields to the C# store on repeated GETs. The writes, fresh
connections and other implementations above remain separate workloads.
