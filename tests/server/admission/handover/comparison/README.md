# Who gets a reply when the listener is full?

[Admission and reuse](../) · [Listener policy](../../../../../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first) · [Comparison #293](https://github.com/davidfowl/wirelab/issues/293)

**A listener can lose no reused requests and still leave clients
without a single reply.** With 16 clients competing for eight slots,
each WireLab server answered every client in both runs. The capped Go
and Kestrel hosts each answered only eight clients per run. nginx gave
every client a first reply within 52 ms, but 57 of 74 reuse attempts
received no bytes. This is an admission tradeoff. RFC 9112
[§9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) permits
idle closure.

## What did the clients see?

[All 48 trials](trials.jsonl) completed 268,790 checked replies. Counts
below sum two five-second trials. Empty means no first byte, shown over
attempts of that kind. Pending is separate. The last column is the
longest first success in milliseconds, including retries, **only for
clients that succeeded**. No trial recorded a refusal during connect
or a partial response. A close after connect can still prevent service.

| Clients | Server | Checked | Empty reused | Empty fresh | Pending | Never served | Last first success |
|---:|---|---:|---:|---:|---:|---:|---:|
| 9 | C# | 1,157 | 0/1,014 | 0/143 | 0 | 0/18 | 155 |
| 9 | Blood | 1,237 | 0/1,079 | 0/158 | 0 | 0/18 | 159 |
| 9 | Rattle | 1,221 | 2/1,076 | 0/147 | 0 | 0/18 | 152 |
| 9 | nginx | 1,194 | 95/1,097 | 2/194 | 0 | 0/18 | 434 |
| 9 | Go | 1,102 | 0/1,086 | 0/18 | 2 | 2/18 | 30 |
| 9 | Kestrel | 1,080 | 0/1,064 | 382/398 | 0 | 2/18 | 44 |
| 16 | C# | 1,460 | 0/1,127 | 0/333 | 0 | 0/32 | 550 |
| 16 | Blood | 1,515 | 0/1,146 | 0/369 | 0 | 0/32 | 581 |
| 16 | Rattle | 1,469 | 0/1,127 | 0/343 | 1 | 0/32 | 582 |
| 16 | nginx | 2,180 | 57/74 | 172/2,335 | 0 | 0/32 | 51 |
| 16 | Go | 1,171 | 0/1,155 | 0/32 | 16 | 16/32 | 37 |
| 16 | Kestrel | 1,120 | 0/1,104 | 3,009/3,025 | 0 | 16/32 | 47 |

[Rattle's two empty reuses](https://github.com/davidfowl/wirelab/issues/309) occurred in round one with nine clients.
Round two had none. One later fresh attempt was unfinished even though
that client already had a reply on an earlier socket. The driver did
not locate the two losses inside the server. Outbound scheduling lag
at p99 reached 49.67 ms on the first Rattle trial and 119.75 ms on
nginx. Keep the misses and repeat with separate machines.

[Later native traces](trace/) recorded five more empty reuses.
In all five, the listener chose to retire the socket before the
client started writing. A separate fresh GET reached dispatch
4.25 ms after its client stopped waiting. These later observations
leave the two original losses unexplained.

### What changes at the defaults?

**Since then Blood serves everyone.** At 9eb7f91d, with one thread no
longer tied to each connection, we ran 129 and 256 clients again in
[three rounds of three seconds](defaults.jsonl). All three servers
answered every client.

| 256 clients, three rounds | Checked replies | Never served | Longest first success, ms |
|---|---:|---:|---:|
| C# | 6,232 to 6,530 | 0 | 2,746 to 2,817 |
| Blood | 10,904 to 11,477 | 0 | 1,063 to 1,083 |
| Rattle | 11,818 to 12,056 | 0 | 61 to 78 |

C# still opens 128 places by default, so half its clients wait for one.
Blood's second fits a connect that the client had to repeat. We did not
trace it. The rest of this section is the older run.

No recorded attempt ended empty in these trials. That observation alone
would hide 231 Blood clients with no reply across the two 256-client runs.
The rest of the servers answered every client. C# reached a first wait of
3.77 seconds. Native Rattle kept the longest first wait under 106 ms
with 256 clients, well below its 512-connection capacity.

| Host | 129 clients, checked / pending | 256 clients, checked / pending | 256 clients never served | Last first success, ms | CPU µs / checked reply | Midpoint PSS, MiB |
|---|---:|---:|---:|---:|---:|---:|
| C# | 16,440 / 0 | 18,661 / 0 | 0/512 | 3,775 | 622.5 | 39.24 |
| Blood | 1,485 / 204 | 1,518 / 461 | 231/512 | 5,598 | 538.4 | 1.62 |
| Rattle | 18,651 / 0 | 34,506 / 0 | 0/512 | 105 | 35.8 | 1.33 |
| nginx | 18,815 / 0 | 37,222 / 0 | 0/512 | 207 | 26.9 | 1.38 |
| Go | 18,229 / 0 | 35,221 / 0 | 0/512 | 213 | 168.2 | 16.49 |
| Kestrel | 17,945 / 0 | 34,191 / 0 | 0/512 | 156 | 331.7 | 64.11 |

The three rightmost columns use the 256-client runs. CPU is the total
divided by checked successes. PSS is the mean of the two samples.
[Replay](report.py) prints both measures for every workload.

## Which policy did we exercise?

One fresh process per trial, plain HTTP/1.1 on IPv4 loopback. The
[driver](run.py) visits all six servers in shuffled order twice for
each client count. The first two workloads target eight client slots.
The others keep each server's defaults and offer the same 129 or 256
clients. A default comparison measures very different amounts of spare
capacity. In particular, 256 clients are only half of Rattle's limit.

| Host | Eight-slot run | Default run |
|---|---|---|
| [C#](csharp/Program.cs) | MaxConnections = 8 | 128 |
| [Blood](../../../../../examples/blood/main.blood) | Eight workers | Eight workers, one per open connection |
| [Native Rattle](../../../../../src/rattle/examples/hello.rs) | Eight workers, eight connections | Eight workers, 512 connections since [#270](https://github.com/davidfowl/wirelab/issues/270) |
| [nginx](nginx.py) | Nine records, including the listening socket | 512 records, one process in both profiles |
| [Go](go/main.go) | The wrapper reserves a slot before Accept, then releases it at close or hijack | No wrapper cap |
| [Kestrel](kestrel/Program.cs) | MaxConcurrentConnections = 8 | Unset |

The following are source and test reviews. We ran the local hosts, not
the upstream test suites.

* nginx uses a [record for the listener](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/event/ngx_event.c#L796-L809)
  and [drains old reusable connections](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c#L1405-L1445).
  Its [keepalive shutdown test](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_keepalive_shutdown.t)
  covers shutdown. We separately checked that eight peers served two
  GETs each, the ninth got a reply and only the oldest closed under
  the configured cap. All nine stayed open at default.
* Go's [Serve](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3771-L3804)
  accepts through a supplied listener. [TestServerConnState](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L4680-L4701)
  distinguishes idle from closed. Queueing is our adapter's choice.
* Kestrel's [middleware](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Middleware/ConnectionLimitMiddleware.cs#L32-L52)
  disposes of excess connections. Its [limit test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/ConnectionLimitTests.cs#L210-L255)
  expects closure without a response. An observed empty connection
  alone cannot identify which component closed it.

## How to read a trial

Each client sends one GET at a time, checks status, length and the full
12-byte body, waits 30 ms and repeats. One pause in twenty is 100–400 ms
instead. Clients honor announced closes and check for idle EOF before
sending. On a missing reply they try a fresh connection. Clients stop
starting attempts at five seconds. Idle sockets are held until every client
finishes or the additional one-second observation window expires.

The host denied private network namespaces. Instead of packet shaping,
we model 10 ms outbound after the client commits to a GET and 10 ms
inbound after the observed result. Actual handshakes and close signals
use ordinary loopback. The outbound delay permits an idle retirement
before the write. It does not prove the server saw those bytes.
The client and server share CPUs. A slow driver can change the outcome.

* `refused` counts refusal or reset during connect. `fresh_empty` and
  `reuse_empty` count no first byte after committing on a new or reused
  connection. A partial head or body is separate. `noticed` is idle
  closure observed before another attempt. It costs no GET.
* `pending` is an unfinished attempt. It can still be connecting or
  waiting for bytes at cutoff. The driver cannot tell whether it reached
  the application. An observed outcome finishes simulated return travel.
* `completed` and `first_ms` have one entry per client. First success
  is measured from trial start, including retries. A null value means
  no success. Never compare successful waits without counting nulls.
* The raw latency triples are median, p99 and maximum in ms. `dispatch`
  measures extra outbound scheduling delay beyond 10 ms. `wire` spans
  local write through full response for successful GETs. It includes
  client scheduling. Fresh and reuse include both simulated delays.
* CPU covers the server process while clients run, including unsuccessful
  attempts. PSS and RSS are one midpoint sample. These short runs include
  JIT activity after one startup GET. They cannot rank sustained performance.

## Reproduce

Libraries at b59517bf, driver and hosts at 19d9dd26. Linux x64, shared
four-CPU quota, Python 3.12, .NET SDK 11.0.101 and runtime 11.0.1, Blood
0.0.19, Go 1.27.5 and nginx 1.31.12 from the pin above. Pinned sources
explain the policies. The installed Go and .NET toolchains built the
applications. For native Rattle we executed the Bazel fastbuild actions
for outbound, http11 and hello with eight source-matched cached helper
trees. The executable matched the native verdict. A clean bootstrap
remains separate. [Binary identifiers](artifacts.sha256) identify this
run. Builds on another host can differ.

From the repository root with the [toolchains](../../../../../docs/guide.md)
and [nginx submodule](../../../../../comparison/) available, run

```sh
source env.sh
f=tests/server/admission/handover/comparison
mod=tests.server.admission.handover.comparison
job=$(mktemp -d)
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$job/nginx-build"
go build -o "$job/go-hello" "$f/go/main.go"
dotnet build "$f/kestrel/Kestrel.csproj" -c Release -o "$job/kestrel" --artifacts-path "$job/build-kestrel" -p:UseSharedCompilation=false
dotnet build "$f/csharp/Hello.csproj" -c Release -o "$job/csharp" --artifacts-path "$job/build-wire" -p:UseSharedCompilation=false
(cd examples/blood && blood build -o "$job/blood")
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :hello)
cp src/rattle/bazel-bin/hello "$job/rattle"
python -m "$mod.run" "$job" > "$job/trials.jsonl"
python -m "$mod.report" "$job/trials.jsonl"
python -m unittest "$mod.test_client" "$mod.test_report"
```

Independent reviewer `async_docs_check` reproduced the three scripted
client checks from an archive of 19d9dd26 and confirmed that pending
connects and pending reads cannot be distinguished in this format.
