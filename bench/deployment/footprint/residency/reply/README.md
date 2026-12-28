# When did the client see the reply?

**In 42 GETs the client had checked the entire response before the
server recorded the return of its send call.** The same order was
possible for 863 more, depending on clock alignment. A successful
local send and a client observing the response are separate events.

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Data](trials.jsonl) · [Prior handler experiment](../progress/) · [Vigil model](../../../../../vigil/models/reply_progress.vigil)

In round 4 with a 32 MiB server heap budget, the largest definite gap
came from wave 20. Times are relative to the scheduled start.

```text
46.699 ms             client starts writing the request
50.000 ms             deadline
56.832–56.843 ms      server about to call Socket.Send
63.936795 ms          client has read the complete status line
63.937256 ms          client has checked the headers and 1 KiB body
72.215–72.226 ms      server records the return of Socket.Send
```

The server thread may be descheduled around either timestamp. These
marks cannot tell us when the kernel finished sending. Even with
perfectly synchronized clocks, imposing an order between the last
two events would give the wrong model.

## Where were the late GETs at 50 ms?

All 1,176,000 GETs passed validation. Of 1,152,000 timed requests,
58,500 missed the deadline in 68 waves. The rest were warmup and
final reuse sweeps. Each row below counts late GETs once. We retain
the original deadline even when a previous wave delayed release.

| Latest observed progress | Stock | 32 MiB | Total |
| --- | ---: | ---: | ---: |
| Client had yet to start writing | 24,521 | 18,255 | 42,776 |
| Write started, server had yet to reach send | 1,046 | 1,120 | 2,166 |
| Server reached send, no return or status recorded | 0 | 9 | 9 |
| Successful return recorded, no complete status line observed | 5,865 | 7,679 | 13,544 |
| Status line read, validation unfinished | 0 | 0 | 0 |
| Clock bounds permit different answers | 4 | 1 | 5 |

A late status read can include network delivery, waiting to run the
client goroutine and reading buffered bytes. In particular, it gives
no timestamp for the first byte arriving at the socket. The 42 cases
above concern the order of two observations across **all timed GETs**.
They do not add another category of late requests.

## What we changed and checked

The [Native AOT probe](host.py) instruments both Linux send paths in
a disposable source export. The [Go client](status.patch) stamps the
return of the first status-line read. The [split-line test](status_test.go.in)
delivers the newline separately from both the earlier bytes and the body.
Each of 1,000 persistent peers has one outstanding request at a time.
[Capture](capture.py) pairs sequences by loopback connection in memory
and discards port numbers. The test requires a single successful full
send per reply. Partial sends and retries need a different trial.

The parent brackets the Go clock origin with `go`, `done` and the
driver duration. For each GET, request write start must precede the
server send stamp and the client must read the status after that stamp.
So for driver origin offset O, the two bounds are

```text
send − statusRead ≤ O ≤ send − writeStart
```

Intersecting them across a launch leaves 8.292–11.212 µs uncertainty.
This assumes monotonic clocks at equal rates, accurate instrumentation
and a correct pairing of requests. The return timestamp never enters
the clock fit. The independent reviewer counted 40 definite cases
even with an additional 1 µs margin and 14 with 1 ms.

[Lean](Reply.lean) proves the six states partition a valid exchange
and that agreement at the two endpoints implies the same answer
throughout the interval. If the answers differ, a third state may
lie between them. We leave those five GETs unclassified. Lean and
[the reducer](reduce.py) agreed on every timed exchange. The reviewer
recomputed the totals separately from the private paired timestamps.

The archive groups GETs within each wave by the five deadline outcomes
at both clock bounds. Each group stores a count, component minima,
component maxima and one measured request with the last check in that
group. Timestamps are relative nanoseconds in write, send, return,
status, check order. [Replay](report.py) checks extrema and examples,
including separate witnesses for all 42 definite reversals. A duplicate
witness now fails. Summaries cannot independently reconstruct pairings,
clock calibration or all counts. [Vigil](replay.py) checks 2,554 endpoint
judgments for the 1,235 measured examples and 42 reversal witnesses.
The nine model scenarios use a 1 ms tick and a 1 s wait guard. The
mutant moves the scheduled start to the send call.

## Measurement costs and failed pilot

Six fresh pairs alternate launch order with 96 timed waves per launch.
The server uses CPUs 0–3, the driver CPU 4, with a shared four-CPU quota.
We observed zero throttled periods. The following are six-launch medians.

| Diagnostic | Server µs/GET | Driver µs/GET | Scheduled p99 ms |
| --- | ---: | ---: | ---: |
| Stock | 13.68 | 17.81 | 121.27 |
| 32 MiB | 12.89 | 16.65 | 97.99 |

The first limited pilot exhausted memory joining 294,003 numbers into
one string **after drain**. We bounded each formatting operation to
384 numbers and restarted both configurations. Neither pilot contributes
to the results. The array, shared counter, clock calls and changed driver
affect timing and memory. Keep the [ordinary p99 regression](../limit/)
and defaults unchanged. This trial cannot rank the two budgets.

## Reproduce

Use the [Linux setup](../#reproduce), Blood and Lean. The first block
replays the archive. For live runs reserve the CPUs above. Here namespace
creation was denied, so we omitted the namespace wrapper and used the
exclusive loopback lock on port 28739.

```bash
set -eu
source env.sh
m=bench.deployment.footprint.residency.reply
bash scripts/ci/vigil.sh
python -B -m unittest "$m.test_report"
python -B -m "$m.report"
python -B -m "$m.replay"
```

```bash
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
q=bench/deployment/footprint/residency/reply
out=$(mktemp -d)
bash "$q/server.sh" "$out/build"
bash "$q/client.sh" "$out/build"
python tools/netns.py taskset -c 0-3 python -B -m "$m.capture" "$out/build" "$out/private.jsonl"
python -B -m "$m.reduce" "$out/private.jsonl" "$out/trials.jsonl" "$out/build"
python -B -m "$m.report" "$out/trials.jsonl" "$out/build"
```

Keep the individual timing file private. The Native AOT executable and
managed input rebuilt byte for byte. Go 1.27.5 records the temporary
source path in the measured client. Rebuilding at the original path
matched. Changing paths changed the binary. The build also produces
an untimed `client-trimmed` that matched across source directories.

| Input | SHA-256 |
| --- | --- |
| Generated Go source | `21f653f9a5bd5484a4b8a1a38c7bde76163ebefc5628a798822dcda2821eca80` |
| Go client with `-trimpath` | `36a9422fb7ee71d8bcb633e204d74209b980ff471dc5143f49be6d3cf1fb3aca` |
