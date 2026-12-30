[Small origin behind nginx](../) / [#485](https://github.com/davidfowl/wirelab/issues/485)

# Did the origin recover while nginx was still running?

**Yes, in three short loopback trials. All three workloads failed.**
The proposed five seconds start when scheduled offers end. Waiting for
the clients to finish before starting the clock would hide more than a
second in every trial.

| Origin | Tail finished | Fresh GET checked | Credit restored | Sockets at baseline |
|---|---:|---:|---:|---:|
| [C#](csharp.jsonl) | 1,023.73 ms | 1,026.54 ms | 1,029.76 ms | 1,064.00 ms |
| [Blood](blood.jsonl) | 1,027.82 ms | 1,029.41 ms | 1,030.27 ms | 1,061.27 ms |
| [Native Rattle](rattle.jsonl) | 1,033.57 ms | 1,034.40 ms | 1,035.16 ms | 1,065.97 ms |

Every column measures from the same cutoff. The tail includes outstanding
clients, driver cleanup and offer accounting. The [observer](../recovery.py)
opens one new connection through nginx, checks the marker body and upstream
200, then queries the origin directly for all 32 MiB of upload credit.
The first socket reading on **each** origin still showed one active TCP
entry. All three returned to their original socket counts with an empty
accept queue, no active TCP entries and no pending send bytes. Only then
did the harness stop nginx. All three origins drained.

The [Linux reader](../sockets.py) counts process socket descriptors and
checks the IPv4 loopback listener belongs to that process. In a [control](../test_sockets.py)
with one pending connection the queue went 0 → 1 → 0 while the descriptor
count went 1 → 1 → 2. A connection can already appear in the TCP table
before accept. Never add the two counts. We exclude TIME_WAIT and count
send queues even after a descriptor closes. These are sequential readings.
They cannot establish a simultaneous state or resolve [#436](https://github.com/davidfowl/wirelab/issues/436).

## What happened during the three seconds?

| Origin | Checked | Refused | Failed | Skipped | Unattempted | Due to checked p99 |
|---|---:|---:|---:|---:|---:|---:|
| C# | 447 | 0 | 0 | 153 | 0 | 575.67 ms |
| Blood | 477 | 0 | 0 | 123 | 0 | 347.63 ms |
| Native Rattle | 493 | 2 | 2 | 54 | 49 | 289.68 ms |

Every [driver exited 1](status.txt). nginx logged all 447 C# and 477
Blood attempts. The Rattle trial had 495 steady log rows for 497 attempts.
Lane 14 saw an upload refusal at offer 74, skipped 94 and failed reading
114. Lane 16 saw a refusal at 76 and failed reading 96. Neither lane
made another attempt. The aggregate log count cannot tell us which two
requests were absent or establish the cause.

**Can a 503 end the connection?** Yes. [RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3)
requires the server to read the request body or close after responding.
[Pinned nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L3035-L3053)
disables keep-alive if it is still reading a body at finalization. The
[load driver](../proxied.py) now retires its connection on a checked
upstream 503. The refusal remains charged. The next scheduled offer
pays for a new connection. No POST is replayed.

A [controlled 100, 503 and EOF](../test_proxied.py) caused incomplete
reads on the next offer with both fixed and chunked uploads on the
original driver. Both controls pass after the change. We kept the
original mixed records. In the [next mixed run](../retained/) all four
steady refusals were followed by a checked offer on the same lane.
None of those refusals occurred on Rattle.

## Repeat the checks

The [recorded driver](https://github.com/davidfowl/wirelab/commit/dcd353e545b0dc6116d84ae6482f069b50739ef4)
ran once per [local app](../slots/) on 30 December 2026. Application
[hashes](../slots/SHA256SUMS) matched before and after. Use the [three-second
command](../mixed/#repeat-one-window) with the updated apps and 64 slots
on each origin. Both nginx 1.31.12 workers, the driver and the application
shared CPUs 0 and 1. These are functional checks on earlier binaries.
They cannot rank implementations or qualify sustained load.

```sh
python3 -B -m unittest bench.soak.origin.test_sockets bench.soak.origin.test_recovery bench.soak.origin.test_proxied
timeout 10 python3 -B tools/netns.py python3 -B -m bench.soak.origin.test_sockets
vigil/bin/vigil check spec/vigil/origin_recovery.vigil spec/vigil/proxy_continue.vigil
```

[Vigil](../../../../spec/vigil/origin_recovery.vigil) checks tails of
2,999, 3,000 and 3,001 ms followed by two seconds of observations. It
rejects restarting the clock and assuming a missing queue reading means
zero. The [two-offer model](../../../../spec/vigil/proxy_continue.vigil)
also catches reusing the first connection and sending a refused upload
twice. Neither model was judged against a build trace.
