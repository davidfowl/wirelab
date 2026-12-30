[Receipts](../) / [Retirement rule](../../../../spec/ACTIVATION.md#when-can-a-proxy-retire-an-origin) / [#467](https://github.com/davidfowl/wirelab/issues/467)

# What if a client stays quiet during rollback?

**All six switches passed.** A fresh GET reached the replacement while
the old origin still had an unfinished POST. nginx closed the idle
connection. The supervisor waited for the old worker to finish, then
stopped the old origin. Only then did the POST client read its complete
reply. Each POST left one receipt in the original process.

With [two workers per generation](workers/), one old worker exited
more than five seconds before the other. Only the last exit allowed
the supervisor to stop the origin.

The [earlier policy](../edge/) waited for every client to use the new
origin. Here the supervisor never asks a client for confirmation. The
trade-off is how long both processes must stay available.

| Application | Reload to fresh GET reply, ms | Body release to observed worker exit, ms | Old origin stop to exit, ms |
|---|---:|---:|---:|
| [C#](dotnet.json) | 109.0 / 107.1 | 5,013.4 / 5,009.0 | 29.9 / 18.0 |
| [Blood](blood.json) | 102.8 / 103.5 | 5,014.1 / 5,015.7 | 11.7 / 21.0 |
| [Native Rattle](rattle.json) | 102.6 / 104.4 | 5,017.9 / 5,009.7 | 16.0 / 6.0 |
| [C# control](control.json), two-second linger | 108.0 / 105.9 | 2,015.7 / 2,010.6 | 78.8 / 27.1 |

Each pair shows promotion then rollback. All times are supervisor
observations, including scheduling and polling. One run per configuration
on private loopback cannot establish deadlines or rank performance.

## Why five seconds?

The supervisor had yet to signal the origin when the delay occurred.
In nginx 1.31.12 a request with a body can [select lingering close](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_core_module.c#L872-L874).
The [close path](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L3047-L3068)
can keep waiting for input after sending the reply. Our client kept
its sending side open. The [default interval](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_core_module.c#L3998-L4003)
is five seconds. Changing only [lingering_timeout](https://nginx.org/en/docs/http/ngx_http_core_module.html#lingering_timeout)
to two seconds moved both C# observations by about three seconds.
The origin grace stayed at five seconds. Budget for both stages. We
kept the default because changing it also changes teardown behavior.

## Which evidence authorizes retirement?

The [driver](run.py) configures [one nginx worker](nginx.conf.in) per
generation. It disables request buffering and upstream retries.

1. Check readiness directly on each process. Finish a GET through nginx
   and leave that connection idle. On another connection, send the POST
   head and one of 9,000 bytes. Observe an accepted TCP connection at
   the old origin after its previous peer is gone.
2. [Reload nginx](https://nginx.org/en/docs/control.html#reconfiguration).
   Its old worker [stops listening and closes idle peers](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/os/unix/ngx_process_cycle.c#L742-L770).
   The test client uses that EOF to time a fresh GET. Require the new
   worker and origin to answer before releasing the remaining 8,999
   bytes. The supervisor watches only the private process log.
3. Require the previous worker's graceful shutdown, exiting and exit
   notices, then the [master's zero exit report](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/os/unix/ngx_process.c#L525-L556)
   for the same process. The [checker](outcome.py) rejects fast termination,
   errors, unexpected worker generations and incomplete evidence. A
   six-second observation timeout fails the trial. No worker shutdown
   timer forces a pass.
4. Stop the old application, check its drain and receipt, then resume
   the upload client's paused transport. Check the response body and
   EOF. Require another GET on the replacement connection. Match
   each request to one nginx attempt by ID, connection, sequence,
   method, worker, origin, status and length.

Each direction uses three downstream connections and four requests.
With readiness checks, the three processes must report 3, 5 and 3
handler calls. The first records POST 1, the second POST 2, the last
none. These are in-memory effects. A crash could lose the report.

## What can we replay?

The [recordings](dotnet.json) preserve hashes, outcomes, application
receipts and supervisor observations in microseconds. Raw nginx logs
and wire bytes were checked live. Timer settings come from the recipe.
[Vigil](../../../../spec/vigil/origin_retirement.vigil) checks order
in the six default [traces](../../../../spec/vigil/traces/origin_retirement.trace).
Both a read and an unread reply fit each projection. The driver checks
delivery and exit status separately. Codex reviewer `rc4_pair_audit`
reproduced the checks from a separate archive of [eee25898](https://github.com/davidfowl/wirelab/tree/eee25898c4d49de26ff8a3bfb6b2ad5a67af1253)
with the four recordings.

```sh
python3 -B -m unittest bench.rollout.receipts.reload.test_notices bench.rollout.receipts.reload.test_outcome
python3 -B -m bench.rollout.receipts.reload.outcome | diff spec/vigil/traces/origin_retirement.trace -
vigil/bin/vigil judge spec/vigil/origin_retirement.vigil spec/vigil/traces/origin_retirement.trace --unit ms
```

On 30 December 2026 we used the [same applications and nginx as #466](../edge/#repeat-the-rehearsal)
on Linux x86-64 with two CPUs. Both Blood programs have identical bytes.
These applications use the RC3 and RC4 library sources. They are separate
from the release archives. Use the same variables and a new output file.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
python3 -B tools/netns.py taskset -c 0,1 python3 -B -m bench.rollout.receipts.reload.run \
  "$server" "$nginx" "$previous" "$candidate" "$out"
```

For the C# control only, put `lingering_timeout 2s;` inside the
`http` block of a temporary copy of the template. Use that copy as
`run.TEMPLATE` before calling `run.capture`. No public traffic ran.
