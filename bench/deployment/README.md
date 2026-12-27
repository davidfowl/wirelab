# How much of the C# store's memory depends on deployment?

[Memory target #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Trial records](trials.jsonl) · [Replay](report.py) ·
[Application boundaries](../../comparison/boundary/#which-application-does-the-benchmark-time)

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
reads done, including server activity during client setup. GET/s uses the client's shorter interval from the first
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
  python -B -m bench.deployment.run "$out" "$out/trials.jsonl"
python -B -m bench.deployment.report "$out/trials.jsonl"
taskset -c 0-4 unshare --user --map-root-user --net python tools/netns.py \
  python -B -m bench.deployment.check "$out" "$out/trials.jsonl"
```

The [functional check](check.py) compares fingerprints with the supplied
record and starts a fresh process per distinct build. Fingerprints cover
the executables, managed application assemblies and configuration files.
They exclude the runtime dependencies and operating system.
