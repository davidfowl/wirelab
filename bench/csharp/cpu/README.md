[.NET experiments](../) · [Connection scale](../../scale/) · [Issue #295](https://github.com/davidfowl/wirelab/issues/295)

# Is the C# store warm after 20,000 GETs?

**The tiered JIT thread was still busy in all five C# processes.**
It used less CPU by the third measurement in every process. Pool
workers used less CPU in only three. Keep both early and later results
when deciding which part of a server to optimize.

The [runnable wait experiment](runnable/) follows both processes
over the same sockets. Increasing senders reduced server CPU per GET
and raised client p99 in all six rounds. Varying only Go parallelism
at four senders gave no consistent latency improvement.

[Two blocking handlers](readiness/) delayed a separate read even after
the socket had data. Compare asynchronous waits and a bounded worker
example under the default pool and a two-worker limit.

## Follow the same process

[Each server](age.jsonl) lived through three windows. A new client
warmed it with 20,000 GETs before measuring another 40,000 in each
window. We kept the server process alive between windows. The
connections changed. Each GET returned three checked bytes.

| Window | Prior GETs | Process CPU | Pool workers | Socket threads | Tiered JIT thread | Server GC threads | Client p99 |
|---|---:|---:|---:|---:|---:|---:|---:|
| First | 20,000 | 140.98 | 69.18 | 14.74 | 52.61 | 0.23 | 2,515 |
| Second | 80,000 | 77.19 | 54.80 | 10.67 | 0.68 | 0.25 | 2,311 |
| Third | 140,000 | 71.34 | 59.57 | 12.17 | 0.80 | 0.22 | 2,424 |

All times are in µs per GET. Each column reports its own median.
The median **paired** change from first to third was −48.04 µs for
the process and −51.72 µs for the thread named `.NET Tiered JIT`.
Subtracting column medians answers a different question. Other
threads also compile and execute code. These clocks cannot tell us
how much of the improvement was caused by compilation.

## Compare the ordinary settings

[Five shuffled rounds](time.jsonl) started fresh processes. Each
row used the same driver, four senders and 40,000 measured replies
after 20,000 warmup replies. The repeat started exactly the same
C# binaries again. Server CPU includes all processes in the group.

| Store | CPU µs/GET | GETs/s | p50 µs | p99 µs | Replacement connections per trial |
|---|---:|---:|---:|---:|---:|
| nginx, four workers | 24.65 | 35,089 | 54.7 | 957 | 38–40 |
| Go | 63.51 | 23,450 | 92.3 | 1,276 | 0 |
| C# | 120.53 | 14,085 | 126.6 | 2,375 | 399–401 |
| C# repeat | 159.85 | 10,850 | 149.2 | 3,292 | 400–401 |

Both C# processes used more CPU than both references in every
round. The identical C# binaries measured 69.43 and 166.62 µs/GET
in round five. These trials shared a four-CPU quota with the client.
Use the paired observations and retain the noise control.

## What if every socket has the same lifetime?

The C# [reuse limit](../../../src/csharp/ServerOptions.cs) is 100
requests. The ordinary comparison charges each store for its own
connection policy. We ran a [separate series](matched.jsonl) in
which a [driver change](matched.patch) sends `Connection: close`
on the hundredth GET per socket. It checks that only that reply
signals close. This measures the advertised lifetime. It does
not wait for TCP EOF. All stores kept the same server settings.

Median server CPU per checked GET in µs, with the same three
measurement windows as above. The last two columns describe the
third window only.

| Store | First | Second | Third | GETs/s | Client p99 µs |
|---|---:|---:|---:|---:|---:|
| nginx, four workers | 44.41 | 33.04 | 40.35 | 23,606 | 1,614 |
| Go | 74.79 | 87.96 | 89.16 | 16,615 | 1,985 |
| C# | 112.73 | 81.02 | 46.63 | 26,853 | 1,096 |

**C# used more CPU than both references in every first window.**
By the third it used less than Go in four of five rounds and less
than nginx in two. C# worker and socket CPU both fell in all five
rounds here. That pattern did not hold in the earlier C# series.
The host varied substantially. Even with matched turnover, these
short trials cannot establish a ranking or attribute the change to
connection policy. All 1,800,000 measured GETs passed.

**Why can 40,000 GETs mean 399 replacements?** At the start of
measurement the four sockets already have some requests behind
them. The counter resets but their ages do not. If the four ages
sum to 100 at the start and 200 at the end, the measured requests
complete (40,000 + 100 − 200) / 100 = 399 lifetimes.

[Lean](Lifetime.lean) proves a range of 397–403 for any completion
order in the four-socket model. The [report](report.py) rejects counts
outside it. The proof assumes the driver replaces each socket after
100 exchanges. A total inside the range alone cannot verify this
rule, so the live driver also checks each reply individually.

## Does counting system calls explain the CPU gap?

We ran [separate processes under strace](trace.jsonl) for 2,048
checked GETs each, again after 20,000 warmup requests, with ordinary
connection policies. No traced timings enter the CPU tables.

| Median calls per GET | All | futex | epoll waits |
|---|---:|---:|---:|
| nginx, four workers | 6.66 | 0 | 0.65 |
| Go | 3.34 | 0.34 | 0.20 |
| C# | 3.37 | 0.46 | 0.48 |
| C# repeat | 3.58 | 0.73 | 0.51 |

nginx opens files and uses sendfile. The other stores serve values
from process memory. nginx made more calls and used less CPU in the
untraced run. Call counts alone give no cost per call. Tracing
changes scheduling and includes background work between attachment
and detachment. Each pair in the JSON is calls and error returns.
A nonblocking read can return an error while the GET still succeeds.

## How we counted

- [Server CPU](threads.py) uses a process clock for each PID. For
  attribution, match Linux task IDs and start times, then subtract
  schedstat runtime for threads with unchanged names. Missing or
  renamed threads and non-atomic sampling leave a signed residual.
  The largest absolute residual in the fresh comparison was 16.96
  µs/GET. Thread roles cannot identify individual methods or
  distinguish spinning from useful work.
- The [scale client](../../scale/main.go) checks status, length and
  every body byte. A disposable copy waits after printing so the
  observer can finish before client teardown. The wall clock includes
  replacement connections. Individual latencies stop before redial.
  The server clock also includes the wait for client sorting and
  reporting. No process-wide socket or thread pool overrides were set.
- The [blocking handler experiment](../DISPATCH.md) remains a separate
  requirement. Low CPU cannot compensate for an unrelated stalled
  handler. The library and its dispatch settings are unchanged.

## Reproduce

Linux x86-64, SDK 11.0.101, server GC, Go 1.27.5 and nginx 1.31.12.
Use the [build commands](../../scale/active/#reproduce) for nginx, Go
and the C# store on 05be2361. [Binary hashes](artifacts.sha256)
identify this run. Replay from the repository root with Python 3.12.

```sh
source env.sh
python -m bench.csharp.cpu.report
python -m unittest bench.csharp.cpu.test_report bench.csharp.cpu.test_calls
lean -DwarningAsError=true bench/csharp/cpu/Lifetime.lean
```

To collect new data use GNU patch, Linux procfs and strace 6.13 with
permission to trace the local child processes. The opt-in control
counts known calls from two disposable processes and checks detach.

```sh
WIRELAB_TEST_STRACE=1 python -m unittest bench.csharp.cpu.test_calls
out=$(mktemp -d)
wirelab_cpu_profile() {
    python tools/netns.py python -m bench.csharp.cpu.run --go-origin "$job/go-origin" --nginx "$job/nginx-build/objs/nginx" "$@"
}
wirelab_cpu_profile > "$out/time.jsonl"
wirelab_cpu_profile --age > "$out/age.jsonl"
wirelab_cpu_profile --trace > "$out/trace.jsonl"
wirelab_cpu_profile --matched > "$out/matched.jsonl"
python -m bench.csharp.cpu.report "$out"
```

This host denied private namespaces. We used ephemeral IPv4 loopback
ports and ran one store at a time without the namespace wrapper.

## Does a blocked application stop unrelated clients?

We reran the [dispatch controls](../DISPATCH.md) on the same source.
With normal pool dispatch, eight of eight probes finished within two
seconds while a handler waited synchronously. Eight of eight also
finished with a blocked producer. Forcing a single inline event loop
reduced each result to zero. With asynchronous waits all eight probes
finished in each single-loop control. All pending probes recovered on
release. One run per case cannot establish a bound under pool saturation.

```sh
dotnet build tests/library/csharp -c Release
python -m bench.csharp.dispatch --check --window-ms 2000
python - <<'PY'
from pathlib import Path
from bench.csharp.dispatch import PHASES, measure

binary = Path("tests/library/csharp/bin/Release/net11.0/Checks.dll")
for phase in PHASES:
    row = measure(binary, "default", phase, "sync", 8, 2000)
    print(phase, row["complete"], row["pending"], row["pool"])
    assert row["complete"] == 8
PY
```
