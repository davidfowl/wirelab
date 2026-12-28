# How much of the C# store's memory depends on deployment?

[Where .NET memory goes at fixed capacity](footprint/) ·
[Rerun with zero-byte reads and buffer returns](heap/sustained/split/) ·
[The smallest footprint we reached](smallest/) ·
[Memory target #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Trial records](trials.jsonl) · [Replay](report.py) ·
[Idle buffers, GC traces and zero-byte reads](heap/) ·
[Application boundaries](../../comparison/boundary/#which-application-does-the-benchmark-time)

## Run the current C# benchmark

See the [paired JIT comparison, Native AOT allocation and GC budget trials](footprint/budget26/)
for newer measurements with 1,000 connections.

The deployment runner defaults to **Native AOT with server GC**.
It takes eight measurements of a fresh store, each with 1,000 open
clients and 20,000 checked GETs after warmup. The report includes
server CPU per GET, throughput, tail latency and process PSS.
The separate functional check exercises the recorded binaries with
pipelines and all 16 generated histories.

From the repository root on Linux x64, use a clean directory for each
publish. The AOT build requires a native linker and the .NET 11 Native
AOT packs. Use the [repository toolchains](../../docs/guide.md).

```bash
set -eu
source env.sh
out=$(mktemp -d)
app=comparison/boundary/csharp
go build -o "$out/active" bench/scale/active/main.go
dotnet publish "$app" -c Release --disable-build-servers -r linux-x64 --self-contained \
  -p:PublishAot=true -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true -o "$out/native"
python -B -m bench.deployment.run "$out" "$out/aot.jsonl"
python -B -m bench.deployment.report "$out/aot.jsonl"
python -B -m bench.deployment.check "$out" "$out/aot.jsonl"
```

To compare against the same application on the shared JIT runtime,
continue in the same shell. The two builds take turns going first
across eight paired rounds. Ratios use AOT divided by shared JIT.

```bash
dotnet publish "$app" -c Release --disable-build-servers -o "$out/jit"
python -B -m bench.deployment.run "$out" "$out/pair.jsonl" --profile compare
python -B -m bench.deployment.report "$out/pair.jsonl"
python -B -m bench.deployment.check "$out" "$out/pair.jsonl"
```

Use `--profile full` to [repeat the original eight-build study](#reproduce-on-linux-x64).
The report and functional check read the profile from the capture.
Older archives must contain the complete original schedule.

## Results from the original study

**Native AOT reduced C# memory in all eight rounds.** Before the first
HTTP request, its median footprint fell below four-worker nginx. At the
last reply, with 1,000 connections open, it still used 4.12 times as much
memory as nginx by the median within-round ratio. Trimming alone saved
about 31% at startup against the self-contained build. That saving had
almost disappeared one second after client exit.

| Proportional memory, MiB | Ready | Warm | Last reply | After client exit + 1 s |
|---|---:|---:|---:|---:|
| C# shared runtime | 31.96 | 55.76 | 66.27 | 72.00 |
| Same C# build again | 31.87 | 55.48 | 65.81 | 72.33 |
| C# self-contained | 32.21 | 56.10 | 66.53 | 72.36 |
| C# self-contained, trimmed | 22.28 | 44.99 | 60.75 | 72.33 |
| C# Native AOT | 6.25 | 26.38 | 36.17 | 38.44 |
| Blood | 1.79 | 1.96 | 2.10 | 2.10 |
| Native Rattle | 1.05 | 1.76 | 1.76 | 1.82 |
| nginx, four workers | 8.19 | 8.78 | 8.78 | 8.78 |

The repeat's last-reply PSS was within 3% of the first C# run in every
round. The Native AOT build used 54.3% to 55.1% of that first run's PSS.
The gap persists after closing the clients. This leaves the cost of
holding connections and the cause of the subsequent rise in C# memory
open. These short runs cannot establish a leak or a steady-state bound.

**Timing was much less repeatable.** The identical C# repeat took
0.33 to 1.82 times the wall time and 0.08 to 5.20 times the p99 latency
within a round. Native AOT spent less server CPU than the shared build
in seven rounds. The noise precludes a speed ranking or a CPU guarantee.

| Store | GET/s | Server µs/GET | Release p50 ms | Release p99 ms | Dispatch p99 ms | Exchange p99 ms | Full overlap / 160 |
|---|---:|---:|---:|---:|---:|---:|---:|
| C# shared runtime | 31,511 | 71.00 | 19.29 | 49.44 | 25.61 | 38.46 | 15 |
| Same C# build again | 39,832 | 54.30 | 13.41 | 42.88 | 22.19 | 33.60 | 13 |
| C# self-contained | 30,918 | 68.37 | 19.66 | 50.08 | 30.67 | 38.44 | 21 |
| C# self-contained, trimmed | 38,201 | 63.84 | 16.65 | 47.39 | 28.85 | 39.94 | 12 |
| C# Native AOT | 44,532 | 35.23 | 13.77 | 42.49 | 32.03 | 27.12 | 17 |
| Blood | 47,566 | 24.92 | 11.96 | 40.42 | 29.68 | 27.24 | 6 |
| Native Rattle | 45,601 | 22.53 | 12.15 | 35.03 | 24.96 | 24.73 | 1 |
| nginx, four workers | 45,362 | 31.31 | 13.11 | 43.04 | 32.03 | 26.91 | 9 |

Each row gives medians over eight starts, except the final column which
counts waves where all 1,000 intervals from write return to verified
reply overlapped. Every trial had an interior memory sample. All 64
starts passed 1,280,000 timed GETs in total, plus 64,000 warmup GETs.
Separate processes passed the [pipeline checks](check.py) on all seven
distinct builds. These included fixed and chunked uploads with and
without Expect, replacement, HEAD, 205, trailers, repeated fields and
16 eight-request [Lean histories](../../comparison/boundary/histories.py)
per build. Lean rejected a model that kept the old value on replacement.
The executable connection is through tests on those inputs.

## What did we hold constant?

All three stores use the public server libraries. The application owns
the map and the routes. The fixture programs are absent. After one PUT
creates a three-byte value, the [Go client](../scale/active/main.go)
opens 1,000 connections serially and checks a GET on each within one
20-second warmup budget. The first socket waits longer than the last.
The waiting times can differ by server and are unrecorded. The client runs
20 barriered waves. Every peer requests the same value on its original connection
in every wave. A new wave starts only after all 1,000 peers have checked
the status, length and bytes 0, 1, 2. No redials or retries.

* C# gets 1,024 asynchronous connection slots. Blood and native Rattle
  each get eight workers and 1,024 slots. We call the [active measurement](../scale/active/run.py)
  directly. Its older trial planner still skips Blood above 166 sockets,
  a limit from before [#270](https://github.com/davidfowl/wirelab/issues/270).
  This series requires measured rows for Blood and leaves the original
  [archive](../scale/active/) intact.
* The [C# application](../../comparison/boundary/csharp/Program.cs)
  reads a concurrent dictionary and reuses the value. [Blood](../../comparison/boundary/blood/main.blood)
  and [Rattle](../../src/rattle/examples/store.rs) lock the map and copy
  the value. This route exercises storage. The [stateless benchmark](../history/)
  answers a different question. Four-worker nginx serves a file with
  sendfile enabled and 4,096 connections per worker.
* The [schedule](run.py) starts a fresh process per trial. Each of eight
  entries occupies each position once. Each possible ordered pair of
  distinct entries occurs once as neighbors within a round. The repeat
  runs the same shared-runtime executable with the same options.
* All .NET builds use server GC. Capture checks the three runtime
  configurations. We checked `gcServer=1` in the Native AOT compiler
  response file separately. A shared runtime can benefit from pages
  shared with other processes. PSS apportions those pages.

## What do the clocks measure?

The runner takes Linux PSS one second after the readiness connection
closes, then after PUT, after warmup, roughly every 25 ms during the waves
and at the done signal with sockets still open. The sampled peak covers
warmup completion through done. A higher peak can fall between samples.
The last reading is one second after the driver has collected the trace
and joined the client. It can include cleanup still in progress. There is
no forced collection. PSS excludes kernel socket buffers and cannot
separate pooled buffers, application allocations, stacks and JIT code.

Server CPU sums process clocks across threads and, for nginx, the master
and four workers. It runs from before the go signal until the driver
reads done, including server activity during client setup.
GET/s uses the client's shorter interval from the first
barrier through the last wave. The driver, client and server shared a
four-CPU quota with affinity to CPUs 0–4. Client dispatch runs from wave
release until write entry. Exchange includes writing, transport, server
work and client validation. The [Lean example](../scale/active/Overlap.lean)
shows why overlap of client waits cannot establish handler concurrency.
Closed-loop waves also slow down when the slowest client falls behind.
The archive stores reduced timings, so replay cannot recompute individual
quantiles from raw peer timestamps.

## Reproduce on Linux x64

The stores are pinned to [561e1983](https://github.com/davidfowl/wirelab/tree/561e1983).
Use the same inputs when comparing with these rows. The capture ran on
Linux 6.18.64 x86-64 (AMD EPYC 9V74), Python 3.12.14, Lean 4.19.0,
.NET SDK 11.0.101, runtime 11.0.1, GNU C++ 14.2, Go 1.27.5, Blood
0.0.19, Rattle 3237c149 and the [pinned nginx build](../../comparison/boundary/build-nginx.sh).
We reused the nginx executable matching the [earlier digest](../scale/active/artifacts.sha256).
The private user namespace denied nginx's supplementary group setup.
nginx reported this at startup and continued with four workers.

The first cached Rattle action graph failed the theorem input audit.
The source-matched graph passed. We reused the matching typed libraries
from the [held upload build](../soak/held/), then ran the native store
body, theorem, verdict and publish actions. The executable matched its
verdict. A clean Bazel build remains a separate check.

Replay the saved data without starting servers.

```sh
source env.sh
python -B -m bench.deployment.report
python -B -m unittest bench.deployment.test_deployment bench.scale.active.test_active
(cd bench/scale/active && go test main.go main_test.go && lean -DwarningAsError=true Overlap.lean)
```

For fresh measurements build outside the namespace. Use an empty output
directory and the [repository toolchains](../../docs/guide.md).

```bash
source env.sh
out=$(mktemp -d)
app=comparison/boundary/csharp
dotnet publish "$app" -c Release --disable-build-servers -o "$out/jit"
dotnet publish "$app" -c Release --disable-build-servers -r linux-x64 --self-contained -o "$out/self"
dotnet publish "$app" -c Release --disable-build-servers -r linux-x64 --self-contained -p:PublishTrimmed=true -o "$out/trim"
dotnet publish "$app" -c Release --disable-build-servers -r linux-x64 --self-contained -p:PublishAot=true -p:CppCompilerAndLinker=g++ -o "$out/native"
(cd comparison/boundary/blood && blood build -o store)
cp comparison/boundary/blood/store "$out/blood"
(cd src/rattle && bazel build --lockfile_mode=error :store)
cp src/rattle/bazel-bin/store "$out/rattle"
cp src/rattle/bazel-bin/store.verdict "$out/rattle.verdict"
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$out/reference"
cp "$out/reference/objs/nginx" "$out/nginx"
go build -o "$out/active" bench/scale/active/main.go
taskset -c 0-4 unshare --user --map-root-user --net python tools/netns.py \
  python -B -m bench.deployment.run "$out" "$out/trials.jsonl" --profile full
python -B -m bench.deployment.report "$out/trials.jsonl"
taskset -c 0-4 unshare --user --map-root-user --net python tools/netns.py \
  python -B -m bench.deployment.check "$out" "$out/trials.jsonl"
```

The [functional check](check.py) compares fingerprints with the supplied
record and starts a fresh process per distinct build. Fingerprints cover
the executables, managed application assemblies and configuration files.
They exclude the runtime dependencies and operating system.

Reviewer `progress_review` independently replayed the archive at
16bbf5b9, reran 13 Python checks and recomputed the PSS columns, reply
count and timing spread from the records. The reviewer did not repeat
the live traffic. The launch and fingerprint helpers were extracted
after capture so the separate functional check could use them too.
