[Performance experiments](../README.md) / [Shutdown rules](../../spec/SHUTDOWN.md)

# Can we replace the server while clients keep sending?

[Try a 1% read-only rollout](canary/) with a local nginx fallback and a switch that works on an existing connection.

[The first GET during stop](first_request/) can go unanswered even if
the client finished writing before the supervisor signalled stop. A
[model](first_request/model/) shows how that can happen while admitted
requests still finish.

[Per-request records](receipts/) show what happened to 23,488 POST
attempts across 120 swaps. Every recorded POST had a validated reply.
Three runs still failed because seven ordinary new connections got no
first GET reply. The original trials below retained only totals.

[Overlapping .NET processes](overlap/) let the replacement serve a queued
GET while the previous process finished an admitted POST. Waiting for
exit first left that POST without a final reply in four deliberately
dependent schedules. The [model](overlap/model/) explains why.
The experiment below measures sustained client traffic across swaps.

`run.py` builds each server twice, once from a pinned older revision and once from the working tree. It runs them in turn on one port while 24 clients send GETs, 8 MiB downloads and small uploads as fast as they can. Each swap stops the running process gracefully, waits for it to exit and starts the other build. Every second swap is a rollback.

Each reply carries the name of the build that sent it. Each process prints how often its handler ran. A mismatch means the number of handler calls differs from the number of validated replies. Neither total can tell us whether a particular request took effect.

| Twenty swaps, ten each way | C# | Blood |
| --- | ---: | ---: |
| Replies from the old and the new build | 25,943 and 26,443 | 25,657 and 24,354 |
| Wrong, mixed or cut replies | 0 | 0 |
| Handler ran and the client got no reply | 0 | 0 |
| Graceful stops that timed out | 0 | 0 |
| Median time to stop | 136 ms | 147 ms |
| Median time that new connections were refused | 194 ms | 154 ms |
| Median requests to retry per swap, 24 clients | 24 | 24 |

[Raw samples](results.csv), from loopback on a shared machine. The old build is 4d43be2.

**A client still has to retry.** On stop, a server closes the connections that are waiting for a request, as [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c#L1461-L1478) and [Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3535-L3557) do. These clients never pause, so on almost every connection a request was already on its way. The client cannot tell whether a handler saw that request. It can safely repeat a GET. For a POST it needs its own way to detect a repeat, such as a key that the application checks.

**When the library binds its own port**, new connections can be refused between processes. We measured the interval from the first failed attempt to the first observed reply from the replacement. This includes startup and service time. A zero duration by itself cannot establish that every connection succeeded.

## What changes when the supervisor owns the port?

The [listener contract](../../spec/ACTIVATION.md) separates queued connections from accepted ones. The supervisor keeps the same kernel socket open. After the old process exits, it queues one additional GET before starting the replacement. It checks the version, length, body and EOF on that original connection. A TCP handshake alone would pass with no worker present.

| Twenty swaps per library on Linux | C# | Blood | Native Rattle |
|---|---:|---:| ---: |
| Ordinary client connections | 511 | 508 | 507 |
| Connection errors | 0 | 0 | 0 |
| First requests without a reply | 0 | 0 | 0 |
| Queued marker GETs answered by the expected replacement | 20/20 | 20/20 | 20/20 |
| Complete replies from older / current build | 11,343 / 10,942 | 9,321 / 10,042 | 10,950 / 9,428 |
| Wrong or partial replies, handler-count mismatches, expired drains | 0 | 0 | 0 |
| Median from process exit to first ordinary reply | 246.75 ms | 85.4 ms | 81.0 ms |
| Unanswered GET / POST attempts on reused sockets during swaps | 392 / 88 | 385 / 90 | 381 / 96 |
| Median unanswered attempts per swap | 24 | 24 | 24 |

[C# and Blood samples](inherited.csv) from the [dfe14d0 runner](https://github.com/davidfowl/wirelab/tree/dfe14d0/bench/rollout) on shared hardware. [Rattle samples](rattle-inherited.csv) use a [different pair of revisions](#native-rattle-with-a-supervisor-owned-listener). Each row records one swap. Reply and connection counts are cumulative. Replies include the initial marker and one per swap. Ordinary connection counts exclude the markers. The `gap_connections` counter records ordinary attempts begun after process exit and before the marker reply. The two unanswered columns count attempts during each swap. `fresh_unanswered` separately tracks all missing first replies. The runner also fails on connection errors outside the swap window.

**C# and Blood version boundary.** The [old revision](https://github.com/davidfowl/wirelab/tree/4d43be2/src) predates the new API. The bind-only run uses it unchanged with the original adapter. In inherited mode [the builder](run.py) copies the listener layer from [04abc43](https://github.com/davidfowl/wirelab/tree/04abc43/src) into a temporary checkout of the old library. That includes C# HttpServer, ServerOptions and the listener methods before `Token` in Server.cs, plus Blood listener.blood and shutdown.blood. Both versions thus share listener fixes including worker and slot handling. The request and response implementations still differ. This tests rolling between two builds that support activation. An unmodified old release cannot inherit a socket.

**Zero observed refusals still allowed a wait of 1,449.6 ms** for the first ordinary C# reply after one exit. A client with a shorter deadline could time out. A finite backlog, a failed supervisor or a slower replacement can still lose new work. In these runs we found no discrepancy between handler and reply totals. Those totals cannot rule out compensating errors or prove exactly-once execution. These runs are separate experiments on a shared machine. Do not compare their throughput.

## What happened on native Rattle?

The [probe](rattle/rollout.rs) uses 64 workers, a five-second drain deadline and the same 24 clients. Each process binds its own socket. The large response writes 512 blocks of 16 KiB. Closing stdin requests graceful shutdown.

| [Twenty swaps](rattle.csv), ten upgrades and ten rollbacks | Result |
| --- | ---: |
| Handler calls / validated replies, older build | 9,299 / 9,299 |
| Handler calls / validated replies, newer build | 11,569 / 11,569 |
| Successful ordinary connections / failed connect attempts | 506 / 1,785 |
| First requests unanswered / wrong or visibly truncated replies | 0 / 0 |
| Unanswered GET / POST attempts on reused connections | 373 / 107 |
| Graceful stops reporting Drained, including the final stop | 21 / 21 |
| Median time to stop | 293.6 ms |
| Median from first failed connect to replacement reply | 369.4 ms |
| Median from exit to first ordinary replacement reply | 94.35 ms |

The handler and reply totals agree even though **480 requests went unanswered**. The server can close an idle connection as the peer starts sending another request. A client cannot infer whether a retry is safe from EOF. Failed connects also count repeated attempts by the same client. All 1,785 connect errors in this run raised ConnectionRefusedError. These shared-machine samples cannot rank the implementations.

Sum the per-row `get_unanswered`, `post_unanswered`, `connect_errors` and `refused_connections` columns separately. Refusals are a subset of errors. Connection, first-request failure, wrong-reply, handler and reply totals are cumulative. Only exited processes have reported handler counts. Compare both versions on the last row, after clients finish and the final process exits. The driver also checks each departing version during the run. A [regression test](rattle/test_accounting.py) requires an ordinary reply from the initial process. Matching zero calls to zero replies used to pass.

The [builder](rattle/build.py) uses the native Rattle compiler and the audited actions for `:hello`. In temporary copies it replaces the example source with the same probe, rebuilds the changed outbound and HTTP libraries and runs the executable's Bodies, Theorem and Verdict stages. It checks the unchanged dependency sources before sharing their compiled outputs. The samples used [4d43be2](https://github.com/davidfowl/wirelab/tree/4d43be2/src/rattle) and [1814877](https://github.com/davidfowl/wirelab/tree/1814877/src/rattle), with a cached audited Bazel action graph and cached unchanged dependencies. The normal command below queries Bazel again. The [recorded driver](https://github.com/davidfowl/wirelab/tree/202933d/bench/rollout) ran locally on Linux.

| Native artifact | SHA-256 |
| --- | --- |
| Compiler | `f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0` |
| Older executable | `f8a152c5ce01dbdf715079f56c44601c533f948606e49493025ea85149acf314` |
| Newer executable | `d1f9d3961aaef18268395f3b6545e029e8fa350390a372ad6b1b28a7577134f9` |

**After the [idle-worker change](https://github.com/davidfowl/wirelab/commit/548afb5)** we rebuilt the library, [sample applications](../../examples/apps) and probe using cached unchanged dependencies. Both apps passed their shared checks. A separate upgrade and rollback between 4d43be2 and 548afb5 recorded 862 older and 1,188 newer handler calls with matching reply counts. All three processes drained. There were 183 refusals and 48 unanswered attempts (37 GET, 11 POST). **One of the 48 was the first request on a new connection.** A handshake can succeed just as the process releases the port. We did not trace that socket or establish a cause. This shorter run cannot attribute the difference to the worker change. The process-owned test records these losses. The inherited test additionally requires a queued request to survive the gap.

### Native Rattle with a supervisor-owned listener

The [first inherited listener](https://github.com/davidfowl/wirelab/commit/baf48c0) and the [grace accounting fix](https://github.com/davidfowl/wirelab/commit/9e4358f) both support activation without a backport. With 24 ordinary clients we alternated ten upgrades and ten rollbacks. All 21 processes reported a clean drain. The [last row](rattle-inherited.csv) includes the final stop. It records 20,378 handler calls and as many complete replies. Subtract 11 older and 10 newer readiness markers to get 20,357 ordinary replies.

Only the marker is deliberately sent before launching each replacement. Of the 507 ordinary connections, 49 began after the previous process exited and before the marker reply arrived. Some could have started after the replacement was already accepting. The first ordinary reply arrived between 18.0 and 460.4 ms after exit.

**A client still lacks an answer to 96 POSTs.** All 477 unanswered attempts were on reused connections. Suppose a client submits a job and sees EOF. The listener can preserve a queued connection, but it cannot tell that client whether a worker created the job. Before retrying, the client needs evidence that the operation is safe to repeat or that it never took effect ([RFC 9110 §9.2.2](https://www.rfc-editor.org/rfc/rfc9110#section-9.2.2)). Aggregate counts cannot answer that question for an individual request.

The [runner at fdbe2f5](https://github.com/davidfowl/wirelab/tree/fdbe2f5/bench/rollout) counts through client completion. A [deterministic test](rattle/test_accounting.py) exposed a stale final count when a gap connection finished after the last readiness check. The runner now samples again after joining the clients. For this run we supplied two prebuilt native commands to `roll`. Both used the [same probe](https://github.com/davidfowl/wirelab/blob/a0d748b/bench/rollout/rattle/rollout.rs) and audited `:hello` actions, rebuilding each HTTP library and reusing unchanged dependencies including outbound. Each published executable matched its native verdict. The command below rebuilds outbound and uses the current checkout for the newer library.

| Native rollout executable | SHA-256 |
|---|---|
| baf48c0 | `49dbce4cea1f40596c0a0ac3295727e71245288fcdacf027e6509a5106635479` |
| 9e4358f | `a4733e1d25613d0abd1c268d4fdc320e5756f3e34b6a55b8a31496ca32658646` |

## Reproduce

Use Linux and a checkout containing the pinned Git revisions.

```sh
source env.sh
python -m bench.rollout.run --csv ../scratch/rebind.csv
python -m bench.rollout.run --inherited --csv ../scratch/inherited.csv
python evidence/check-rollout.py
```

The [short check](../../evidence/check-rollout.py) exercises both modes in both directions. It discards a new connection before its first reply and separately builds bind-only servers without a grace period. Both controls must be detected. The [activation check](../../tests/library/README.md#preserving-the-accept-queue) also starts a new process before the old upload finishes.

For native Rattle on Linux x86-64, first build the public example with the [pinned toolchain](../../scripts/setup-toolchains.sh). The probe uses the resulting native library dependencies. The default rollout command above runs C# and Blood.

```sh
source env.sh
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :hello)
python -m unittest bench.rollout.rattle.test_accounting
python -m bench.rollout.run --servers Rattle --swaps 20 --csv ../scratch/rattle.csv
python -m bench.rollout.run --servers Rattle --inherited --swaps 20 --csv ../scratch/rattle-inherited.csv
```
