[Origin workload](../) · [Release limits](../#release-limits)

# Run the HTTP driver separately

A missed turn still counts when the load generator was late. Move it
off the origin host so that a busy client cannot spend the origin's
CPU budget. Keep nginx, the CPU observer and the private origin on the
same host, with only the origin in the four-vCPU, 512 MiB cgroup.

## What worked on RC8?

Five seconds at 100 offers/s on two shared CPUs, one process per role,
with the [RC8 load archives](../../../../evidence/server_build/97696b55/load/)
and nginx 1.31.12 on private loopback. Each row started fresh. The C#
process used .NET 11 JIT, two visible processors and a 96 MiB GC limit.

| Server | Checked | Upload refused | Skipped while busy | Skipped while free | Recovery |
|---|---:|---:|---:|---:|---:|
| C# | 408 | 0 | 22 | 70 | 1,431 ms |
| Blood | 466 | 0 | 3 | 31 | 1,188 ms |
| Native Rattle | 463 | 2 | 5 | 30 | 1,245 ms |

All three commands exited 1. Every attempt matched one nginx upstream
entry. All three origins returned the full 32 MiB of credit and drained.
All missed scheduled starts. These short checks exercise the handoff
only. They tell us neither the sustainable rate nor which server is faster.

To repeat one control using the retained load ZIP and nginx binary,
start in the repository root. Supply a new output directory.

```sh
revision=97696b5577fd0298012d3521e4e7ba100a55830c
records=evidence/server_build/97696b55
export DOTNET_PROCESSOR_COUNT=2 DOTNET_GCHeapHardLimit=0x6000000
python3 -B tools/netns.py taskset -c 0,1 python3 -B -m bench.soak.origin.split.host \
  --control --records "$records" --revision "$revision" --language dotnet --root left \
  --archive "$archives/load-dotnet.zip" --nginx "$nginx" --rate 100 --output "$out"
```

The control starts a child driver. It omits the candidate identity and
CPU verdict. The two records in `traffic.jsonl` retain individual turns
and the nginx log, including failed controls.

## How do we check the C# application limits?

Use the [external counter](Counter/Program.cs) with .NET 11 on Linux.
The counter opens one short EventPipe session before nginx starts
and another after recovery and nginx shutdown, before the last credit
query. Both sessions read the same process's cumulative
`System.Runtime` metric `dotnet.gc.heap.total_allocated`. This
approximate count includes allocations from meter setup and background
work. It excludes native allocations. Keep the raw readings and the
counter DLL hash. An ambiguous reading cannot establish a close pass.

The [queue observer](queueing.py) uses Linux procfs. It also needs
iproute2 for `ss` at the two endpoints. A zero reported listen limit
cannot establish the effective backlog. Each sample records its start
and finish. Allow at most a second from the beginning of a sample to
the end of the next. Each field can reflect a different instant.

Build the external counter outside the source tree. For a control
use a fresh directory and the same variables and environment as above.

```sh
dotnet build bench/soak/origin/split/Counter/Counter.csproj -c Release \
  --artifacts-path "$build" --disable-build-servers
counter="$build/bin/Counter/release/Counter.dll"
python3 -B tools/netns.py taskset -c 0,1 prlimit --nofile=512:512 \
  python3 -B -m bench.soak.origin.split.host --control --counter "$counter" \
  --records "$records" --revision "$revision" --language dotnet --root left \
  --archive "$archives/load-dotnet.zip" --nginx "$nginx" --rate 100 --output "$out"
python3 -B -m bench.soak.origin.split.application "$out"
```

The [RC8 control](../../../../evidence/server_build/97696b55/resources/observed/)
exited 1. The application replay always reports a control as unqualified.
A missing or inconsistent record exits 2. Do not give payload credit for
an unverified upload. See the [allocation formula](../#c-application-budgets).

## What does a separate host need?

Use two private test machines running the same harness revision. The
operator supplies a duplex byte stream between their standard input and
output, plus a private route to the single nginx endpoint. Neither role
opens a control listener or configures forwarding. Keep diagnostics on
stderr. Record the machines, route, endpoint correspondence and cost of
any forwarding. Keep both processes outside the origin group.

1. On the origin host, use the same archive arguments as above. Set
   the C# processor count to four. Keep the 96 MiB heap limit,
   `prlimit --nofile=512:512` and `--counter "$counter"` for C#.
   Run the host outside the private loopback control wrapper. Replace `--control` with
   `--origin-group "$leaf" --drift-ppb "$drift" --error-ns "$error"`.
   Supply positive, independently established [clock bounds](../#how-much-can-the-two-clocks-disagree).
   The host reports nginx's ephemeral loopback port on stderr.
2. Within two minutes, present that endpoint on the driver machine's
   loopback interface and connect the control streams. Start
   `python3 -B -m bench.soak.origin.split.driver "$local_port"` there.
   Use one exclusive, fresh endpoint and log per trial. Offer IDs
   repeat between trials. The log alone cannot prove machine placement.
3. Keep `plan.json`, `traffic.jsonl`, `samples.jsonl` and `score.json`.
   On failure preserve partial files and stderr. Replay independently
   with the original archive and records. For C# also run the
   application replay above and require both scores to pass.

```sh
python3 -B -m evidence.server_build.trial --records "$records" --revision "$revision" \
  --language dotnet --root left --archive "$archives/load-dotnet.zip" \
  --plan "$out/plan.json" --replay "$out/traffic.jsonl" "$out/samples.jsonl"
```

The [host](host.py) stamps the first driver message. The driver retains
send and receive times. [Calibration](calibration.py) includes all
asymmetric transit and drift through cutoff. The host saves the plan
before the idle sample. It sends permission only after the observer and
the origin agree on a listener. The driver must accept before its start.
Both receipts, the plan digest and the timed CPU observations must agree
on replay. The archive reader checks files again after drain.

The driver sends a small completion message before the full report.
The host charges the delivery delay, the whole clock uncertainty and
another five seconds of possible drift to recovery. It verifies a fresh
GET through nginx locally, checks credit and waits for the original
socket count and empty queues. This checks recovery at the proxy.
A failure on the route back to the driver needs separate evidence.

One score covers a single uninterrupted 100/s or 200/s trial. Release
also needs the repeated starts, 400/s stress observations, quiet memory
and thread checks, measured proxy costs and rollout in the
[release plan](../#release-limits). No separate-host run is recorded here.
