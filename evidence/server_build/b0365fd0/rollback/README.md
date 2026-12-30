[Server RC4](../) / [Operations #10](https://github.com/davidfowl/wirelab/issues/10)

# Did nginx stop forwarding after a failed origin?

**Yes, for all three RC4 examples.** nginx masked 3 upstream 502s.
All 12,488 client replies were HTTP/1.1 200 with exactly `Hello World!`.
Of 6,000 requests after cutoff, 56 were selected and none were forwarded.

| Example | Healthy forwards out of 2,000 | Outage GETs | Masked 502s | First failed GET start to observed cutoff | Selected after cutoff | Forwarded after cutoff |
|---|---:|---:|---:|---:|---:|---:|
| C# | 18 | 277 | 1 | 3.899 ms | 16 | 0 |
| Blood | 21 | 53 | 1 | 1.731 ms | 19 | 0 |
| Native Rattle | 20 | 158 | 1 | 5.985 ms | 21 | 0 |

The [observations](results.jsonl) include the later time the monitor
returned. The first interval begins with the request that exposed the
failure. It excludes the wait for that sample after the process stopped.
Each example ran once with random 1% selection, so these times cannot
establish a deadline or rank the servers.

After sampling switched off, the original client sent a GET on its
existing connection and 1,999 more GETs used new connections. The
[accounting check](../../../../bench/rollout/canary/automatic/run.py)
required evidence that nginx selected some of them and still answered
locally. A client 200 alone would miss a failed upstream attempt.

## What did we run?

On 30 December 2026 we used the [first verified build](../) from
each archive on Linux x86-64 with .NET 11.0.1 and Python 3.12.14.
The nginx 1.31.12 SHA-256 was
`a5a41b9efc9be2d523c9a044966d0aefa6a9bc0df4981c00646036667e512140`.
The example files and nginx matched their hashes before and after.

Follow the [rehearsal instructions](../../36afed90/rollback/#reproduce)
using **RC4 archives** at `b0365fd0` and the **harness** at
[fddf29c4](https://github.com/davidfowl/wirelab/tree/fddf29c440fcffe32886b6e1934308fb14ce3fb8/bench/rollout/canary/automatic).
Run both `test_account` and `test_watch` before the rehearsal. All
21 controls passed. The updated monitor allows up to 250 ms for a
partial log line to finish. It cannot explain [RC3's early stop](../../36afed90/rollback/#why-is-rattle-still-open)
after the original log was discarded.

This checks one read-only route switching to a static reply on private
loopback. Rollback to a previous version, pending writes and sustained
traffic remain open under [#10](https://github.com/davidfowl/wirelab/issues/10).
