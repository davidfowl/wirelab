[Native Rattle](../) / [Server progress](https://github.com/davidfowl/wirelab/issues/9)

# What can one worker do while a reader stops?

A client on a reused connection wants a two-byte reply. A second
client has stopped reading a chunked response. Will the first client
have to wait for the second client's two-second write timeout?

**With one worker it depends on the producer and the holding budget.**
The [push callback](../../../src/rattle/checks/outcomes.rs) stays on
the worker until its write returns. With `Response::pieces`, the
[writer](../../../src/rattle/src/lib.rs#L370-L404) can set the reply
aside and serve the first client. The [listener](../../../src/rattle/src/room.rs#L315-L327)
must have room to hold the pending output. When one piece alone
exceeds the configured limit it keeps its worker. A four-byte limit
deliberately forces this case with a 64 KiB piece.

For an application serving large responses, prefer `pieces` when the
producer can return promptly between pieces. Allow room for the framed
piece and headers in [`max_pending_response_bytes`](../../../src/rattle/README.md#sizing-pending-responses). A spare worker helps
with one stalled push callback. Both workers can still be occupied by
[two such callbacks](../../../tests/server/writer_pressure/).

## How much room does a piece need?

With four bytes of upload credit, the old default also gave the listener
four bytes for pending output. Raising that limit to free a worker would
also admit more upload data. A listener can now size these independently.

A subsequent 64 KiB chunk costs **65,545 bytes**. Count seven for
`10000\r\n`, 65,536 for data and two for `\r\n` (RFC 9112 §7.1).
The [writer](../../../src/rattle/src/lib.rs#L358-L408) keeps this entire
piece after a partial write. The first piece also carries the head.

[Two runs in opposite order](budget.jsonl) used one native Rattle build
and one worker. Each row includes 999 scheduled GETs per run. Each target
was one second from its due time. The other writer had two seconds.

| Producer | Upload bytes | Pending bytes | Late out of 1,998 | Scheduled p99 in ms |
| --- | ---: | ---: | ---: | ---: |
| pieces | 4 | inherited 4 | 1,998 | 1,884 / 2,005 |
| pieces | 64 MiB | 0 | 1,998 | 2,008 / 2,177 |
| pieces | 4 | 65,544 | 1,998 | 1,998 / 2,074 |
| pieces | 4 | 65,545 | 0 | 451 / 71 |
| pieces | 4 | 65,546 | 0 | 2 / 33 |
| stream | 4 | 65,545 | 1,998 | 2,017 / 2,031 |

At equality the first probe took 0.47 / 0.49 ms. The driver itself
was 450 / 70 ms late at p99. Server CPU varied from 65 to 196 µs per
probe at equality and 49 to 100 µs with the inherited limit. RSS at EOF
was 5,096 KiB versus 5,088 / 5,084 KiB. These shared-host runs show when
the worker became available. They cannot rank speed or bound allocations.

For each pending limit a separate buffered test holds four upload bytes,
requires a concurrent request to get 503 and checks another four-byte POST
after release. The [decision model](../../../spec/vigil/reply_budget.vigil)
checks the arithmetic and four deliberate mistakes. The [trace judge](report.py)
checks observed progress and recovery separately. The live test infers
worker availability from replies. It cannot see the internal parking call.

## How can p99 miss a two-second wait?

On the second one-worker stream trial, p99 from send to verified
reply was **0.21 ms**. From the original due time it was **2,017 ms**.
The first send went out within 4 µs of its target. One slow exchange
held up the next 998 sends. A percentile based only on time after
send hides both the outlier and the delay it imposed on the driver.

[Recorded trials](results.jsonl) on `75a1227a`, first block / reverse
block in milliseconds. The last column counts requests over one second
from the original due time across both blocks. The normal holding budget
is 64 MiB. The `tight` control uses the same pieces with four bytes.

| Workers | Output | First probe | Send p99 | Scheduled p99 | Late out of 1,998 |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | control | 0.09 / 0.12 | 10.17 / 1.25 | 45.90 / 1.82 | 0 |
| 1 | stream | 2,042.83 / 2,024.86 | 2.09 / 0.21 | 2,066.94 / 2,017.24 | 1,998 |
| 1 | pieces | 0.28 / 0.46 | 1.00 / 4.71 | 1.65 / 41.53 | 0 |
| 1 | tight | 2,035.24 / 2,011.46 | 14.21 / 0.20 | 2,035.39 / 2,004.69 | 1,998 |
| 2 | control | 0.22 / 0.17 | 0.96 / 0.50 | 1.96 / 1.39 | 0 |
| 2 | stream | 0.24 / 0.23 | 11.45 / 0.54 | 64.19 / 1.42 | 0 |
| 2 | pieces | 0.23 / 0.30 | 0.85 / 2.65 | 5.47 / 5.83 | 0 |
| 2 | tight | 0.21 / 0.23 | 1.03 / 1.56 | 2.20 / 25.96 | 0 |

Every probe connection eventually delivered all 1,000 replies, and a
new connection succeeded within 103 ms. Four stalls caused 3,996 late
requests. The [independent run](independent.jsonl) on the earlier
[`ddeb4340` fixture](https://github.com/davidfowl/wirelab/tree/ddeb4340/tests/server/writer_pressure)
had the same four failures and no other misses. The shared host was
also compiling during that run. Compare the outcome patterns only.
Both native builds used audited Bazel actions with cached dependencies
on Linux 6.18.64. Each row records its executable hash, server CPU,
RSS, send lag, send-to-reply and scheduled latency.

Only one request is outstanding on the probe socket. Its final scheduled
start is `floor(998 × 1,000,000,000 / 1,024)` ns after the first.
If the first reply takes longer than **1.974609375 seconds**, all 999
targets are already lost. Even a zero-duration catch-up cannot help.
[Lean](Lateness.lean) proves this from reply order and the schedule.
The [replay](report.py) checks the implication on each observation.
Neither proof nor replay establishes that a server spent two seconds
executing every request.

## Which clocks and outcomes did we check?

1. Start a fresh native `handler_checks --outcomes` process. Warm one
   connection with a GET. The control continues without another client.
   Otherwise request a stream of 64 KiB chunks with a second GET queued
   behind it. Pause after the first chunk header and payload byte. Wait
   100 ms and require queued server output on that exact TCP connection.
2. The [driver](run.py) schedules requests 2 through 1,000 at 1,024/s
   on the original connection. Only one is outstanding. Deadlines stay
   on the original clock even during catch-up. Check the status,
   Content-Length and exact body, then require the server to announce
   closure on reply 1,000 and send EOF. Read the outcome pipe concurrently.
3. If the first probe socket stays unreadable for a second, check that
   the slow socket still has queued bytes. For early completions, check
   queued output again after probe EOF and before observing expiry.
   As in the [writer check](../../../conformance/writer_pressure.py),
   the lower bound is 1,950 ms from sending the slow request, the upper
   bound is 2,700 ms from reading its first body byte. Here the observation
   is the adapter's timeout report. Pipe and driver scheduling contribute
   to the times. The check cannot locate the exact worker release instant.
4. Require a fresh GET within one second while the slow reader is still
   paused. Then read its entire returned prefix to the reset, checking chunk
   bytes and rejecting a last chunk or a successor response (RFC 9112
   §§7.1 and 8). Require drain and agreement with the native outcome totals.
   CPU covers server threads during the scheduled probes through EOF.
   RSS is a snapshot at that point. The observer and loopback traffic
   share the machine with the server.

The [Vigil scenario](../../../spec/vigil/writer_reuse.vigil) checks the
recorded order of the first and last probe, timeout, EOF and recovery.
A timeout before the last probe violates `progress`. The historical
check must reproduce the violation even when recovery succeeds. Python
checks bytes, timing and the data for all intermediate requests. The
scenario uses ordinal ticks. This finite check gives no sustained-load
guarantee or comparison with the old scalar writer.

## Reproduce on Linux

Build the [native fixture](../../../src/rattle/) with the pinned tools.
The driver requires its adjacent verdict to match before and after
every trial. Each run reverses trial order for the second block.

```sh
source env.sh
scripts/ci/vigil.sh
lean -DwarningAsError=true bench/rattle/writer_reuse/Lateness.lean
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
out=$(mktemp -d)
python -B -m bench.rattle.writer_reuse.budget src/rattle/bazel-bin/handler_checks > "$out/budget.jsonl"
python -B -m bench.rattle.writer_reuse.run src/rattle/bazel-bin/handler_checks > "$out/live.jsonl"
python -B -m bench.rattle.writer_reuse.report "$out/live.jsonl"
```

The budget check requires the exact success and stall pattern above.
The original report exits unsuccessfully for any progress miss. To check the saved
evidence and rejection controls separately, run
`python -B -m unittest bench.rattle.writer_reuse.test_report bench.rattle.writer_reuse.test_budget`.
