# What does draining a request cost?

Each server reads one byte and signals the peer. The [Linux driver](request_readers.py) then sends the remaining bytes to the library’s drain operation. It checks for completion, an empty 200 response and successful reuse for a second request. No adapter retains the rest of the content.

The table gives median **process CPU milliseconds** and **resident MiB before → after** across five fresh processes per cell. The [60 observations](request-readers.csv) include the process high-water mark at the second sample.

| Size | Framing | C# on .NET 11 | Blood | Native Rattle |
|---|---|---:|---:|---:|
| 64 KiB | Fixed | 59.259 · 30.79 → 31.55 | 0.196 · 1.77 → 1.78 | 0.061 · 1.13 → 1.13 |
| 64 KiB | Chunked | 67.345 · 30.80 → 31.85 | 0.333 · 1.77 → 1.78 | 0.054 · 1.14 → 1.15 |
| 1 MiB | Fixed | 59.361 · 30.81 → 31.71 | 0.983 · 1.77 → 1.78 | 0.382 · 1.13 → 1.14 |
| 1 MiB | Chunked | 72.260 · 30.82 → 31.84 | 1.137 · 1.77 → 1.78 | 0.504 · 1.15 → 1.16 |

The larger requests carried 960 KiB more data. For each server and framing, median RSS after the drain changed by less than 0.17 MiB. The two samples can miss temporary storage. The [managed allocation experiment](csharp#reading-a-request-body) answers a different question about copying and allocating inside .NET.

The CPU interval starts after the first-byte event and ends after receiving the 200. It includes all server threads, event reporting, response serialization and any first-use compilation during the interval. The .NET fixed-length times are close despite a 16-fold increase in payload size. A warm run over many connections is needed to separate recurring cost from startup work. Blood uses a separate task for the event stream. The peer is outside the measured process.

## Replay

Build the [test adapters](../tests/library#streaming-server-input). The driver rotates server order, waits for Continue and sends either a fixed body or two chunks with an empty trailer section. It writes adapter hashes to stderr. A failed response or missing successor stops the run.

```sh
source env.sh
python -m bench.request_readers --trials 5 > /tmp/request-readers.csv
```

These are development binaries on shared Linux. They establish neither maximum memory nor speed under sustained traffic. Applications which keep bytes need their own limits. Slow consumers, concurrent drains, cancellation and shutdown still need measured budgets.
