# What happens when every client wants a reply?

[Connection scale](../) · [HTTP/1.1 stores](../../../comparison/boundary/) · [Comparison tracker #294](https://github.com/davidfowl/wirelab/issues/294)

The earlier benchmark kept four GETs in flight while up to 1,000
connections took turns. Here each client has its own warmed connection.
Twenty times, the driver releases them together and waits for **every
client** to check its reply before starting the next wave. There are no
replacement connections or retries.

**890,000 checked replies in 85 measured trials.** The other five rows
record Blood's worker limit at 1,000 clients. Every measured trial
finished on the original sockets. Neither this result nor the number of
open sockets establishes 1,000 simultaneous handlers.

[The current Blood listener](../workers/) completed all five
1,000-client trials with eight workers. We keep those results separate
from this earlier capture. New runs exercise every size.

## Did the clients actually overlap?

On each socket we timed the interval from local write return until the
client finished checking the reply. A client waiting to be scheduled
after its reply arrived can still be in that interval. A client still
writing is outside it. The middle column counts waves where **all**
1,000 such intervals overlapped for at least one clock tick.

| 1,000 clients | Full overlap / 100 waves | Largest overlap | p99 to start writing, ms | p99 from write start through check, ms |
|---|---:|---:|---:|---:|
| C# | 15 | 1,000 | 17.69 | 26.62 |
| Rattle | 0 | 998 | 20.70 | 44.71 |
| nginx, one process | 5 | 1,000 | 18.97 | 50.23 |
| nginx, four workers | 1 | 1,000 | 41.09 | 37.49 |
| nginx, same four-worker build again | 3 | 1,000 | 12.80 | 21.04 |
| Go | 8 | 1,000 | 28.51 | 43.95 |
| Node | 7 | 1,000 | 31.09 | 141.92 |
| Kestrel | 35 | 1,000 | 31.98 | 125.04 |

[Lean](Overlap.lean) gives two possible server schedules for any
number of clients. Every write returns at tick 1. All clients finish
checking at tick N + 3. One schedule serves a client per tick, the
other serves everyone at tick 2. Both fit the same observations.
This is a proof about what can be inferred from timestamps. To
measure actual handler concurrency we need correlated server events.

## How much did the work cost?

Medians of five shuffled rounds. p50 and p99 run from wave release
through full response validation, so they include client dispatch.
Each percentile is computed within a trial before taking its median.
Adding separate p99 values would mix different requests.

| Clients | Server | Checked/s | CPU µs/GET | p50 ms | p99 ms | Sampled peak PSS MiB |
|---:|---|---:|---:|---:|---:|---:|
| 100 | C# | 28,656 | 48.02 | 1.60 | 12.01 | 37.21 |
| 100 | Blood | 30,813 | 50.01 | 1.50 | 5.73 | 15.27 |
| 100 | Rattle | 46,107 | 21.76 | 1.42 | 3.96 | 1.35 |
| 100 | nginx, one process | 40,368 | 16.81 | 1.02 | 7.82 | 2.79 |
| 100 | nginx, four workers | 70,340 | 17.81 | 0.75 | 3.10 | 8.17 |
| 100 | nginx, repeat | 29,402 | 33.77 | 1.47 | 6.93 | 8.19 |
| 100 | Go | 34,401 | 56.41 | 1.39 | 11.05 | 12.60 |
| 100 | Node | 7,007 | 195.15 | 6.23 | 43.29 | 51.42 |
| 100 | Kestrel | 10,489 | 185.83 | 4.63 | 18.55 | 62.75 |
| 1,000 | C# | 42,860 | 54.31 | 15.53 | 31.86 | 63.15 |
| 1,000 | Blood | Worker limit | — | — | — | — |
| 1,000 | Rattle | 36,130 | 40.87 | 14.59 | 60.22 | 1.56 |
| 1,000 | nginx, one process | 28,713 | 31.33 | 19.18 | 63.78 | 3.23 |
| 1,000 | nginx, four workers | 28,888 | 50.98 | 16.78 | 58.19 | 8.69 |
| 1,000 | nginx, repeat | 56,433 | 26.80 | 10.94 | 27.18 | 8.67 |
| 1,000 | Go | 44,451 | 51.38 | 13.51 | 51.50 | 40.59 |
| 1,000 | Node | 11,295 | 116.80 | 26.84 | 152.86 | 82.04 |
| 1,000 | Kestrel | 16,158 | 155.39 | 42.99 | 148.15 | 94.50 |

**The speed ranking changes with the control.** At 1,000 clients C#
and Rattle each finished more GETs/s than the first four-worker nginx
series and fewer than its identical repeat. The repeat's p99 ranged
from 0.106 to 3.952 times the original in paired rounds. A common
four-CPU quota, client scheduling and runtime warmup all limit this
comparison. Repeat with dedicated capacity before making a speed claim.

## What did we measure?

* One fresh process for each row of the [trial records](trials.jsonl).
  The [driver](run.py) puts three bytes in the store, opens each
  connection and checks a GET before releasing the first wave. One Go
  goroutine per peer. [The client](main.go) requires HTTP/1.1 200,
  one length of three, body bytes 0, 1, 2 and no announced close.
  A silent close after the last reply can escape observation.
* This capture gave C# and Blood 24 spare slots, Rattle eight workers
  and at least 512 slots. Blood then needed one worker per connection
  and capped workers at 190 on four CPUs. nginx uses sendfile.
  All connections use IPv4 loopback.
* Throughput includes waiting for the last client at each barrier.
  CPU sums process clocks for the server and its workers between the
  driver's go and done signals. This interval also covers preparing
  the client goroutines. JSON encoding follows the done signal.
* PSS sums shared pages proportionally. We sample after the PUT,
  after warmup, approximately every 25 ms while waiting and at done
  with client sockets still open. The peak column uses warmup through
  done. Three short runs had only the endpoints in that interval.
  Sampling can miss a larger peak. This run does not measure recovery.
* [Replay](report.py) checks every planned row, latency bounds and
  per-wave counts. Trial records retain quantiles, peak waiting clients
  and elapsed time per wave, plus memory samples. Per-peer timestamps
  are reduced during capture. Replaying cannot recompute their quantiles.
  Reviewer `admission_gap_reviewer` independently confirmed round one's
  178,000 checks at 1b9034b7. Two altered summaries originally passed.
  Replay now rejects a median above the wave bound and zero waiting
  intervals when write and exchange quantiles differ.

## Reproduce

Linux x86-64, Python 3.12, .NET 11.0.101 SDK, Go 1.27.5, Node 24.22.3,
Blood 0.0.19 and nginx 1.31.12 at the [project pin](../../../comparison/boundary/build-nginx.sh).
Hosts at e31d13b8 and client at 1b9034b7. [Artifact hashes](artifacts.sha256)
identify this run. Native Rattle reused eight source-matched cached
dependencies, rebuilt outbound, http11 and store with audited Bazel
actions and matched the store verdict. Clean bootstrap remains open.

From the repository root, replay without launching listeners.

```sh
source env.sh
a=bench/scale/active
python -m bench.scale.active.report "$a/trials.jsonl"
python -m unittest bench.scale.active.test_active
(cd "$a" && go test main.go main_test.go)
lean -DwarningAsError=true "$a/Overlap.lean"
```

For a new matrix, prepare the [toolchains](../../../docs/guide.md) and
nginx submodule, then run the following. This host denied namespace
creation. We omitted the launcher and used ephemeral loopback ports.

```sh
job=$(mktemp -d)
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$job/nginx-build"
go build -o "$job/go-origin" comparison/boundary/origin.go
dotnet build comparison/boundary/csharp -c Release -p:UseSharedCompilation=false
dotnet build comparison/boundary/kestrel -c Release -p:UseSharedCompilation=false
(cd comparison/boundary/blood && blood build -o store)
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :store)
python tools/netns.py python -m bench.scale.active.run --go-origin "$job/go-origin" --nginx "$job/nginx-build/objs/nginx" > "$job/active.jsonl"
python -m bench.scale.active.report "$job/active.jsonl"
```
