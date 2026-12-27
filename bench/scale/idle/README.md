# What does an idle connection cost?

[Connection scale](../) · [Active clients](../active/) · [Issue #294](https://github.com/davidfowl/wirelab/issues/294)

**530,000 measured GETs passed on the original sockets.** All 125
supported trials completed. Blood's worker bound excluded the ten
larger trials. At 10,000 warmed connections, median process PSS was
2.95 MiB for native Rattle, 10.89 MiB for one nginx process and
265.93 MiB for C#. Kernel socket memory is outside PSS. These short
trials do not establish the memory budget of an entire deployment.

[The current Blood listener](../workers/) completed all ten previously
excluded trials. With 10,000 quiet connections it used 5.73 MiB
median PSS. Compare against the references in that same run.

A server can spend CPU without new requests. In five ten-second
observations with no connected clients, Blood recorded about 124
context switches per second at the median. Rattle had no measurable
switches in the median observation. Both used the same three-byte
store. Blood had 124 worker slots and Rattle had eight workers.

We also wanted to know how long a client waits for a response after
an idle period, and how much memory remains after the clients leave.
Every reuse must work on the original socket. A new connection cannot
hide an old one that stopped working.

## Before and after 100 connected clients

[Five shuffled rounds](quiet100.jsonl) ran one fresh process per
entry. We put three bytes into each store and closed that connection.
After observing the empty listener for at least ten seconds, we
warmed 100 connections with one GET each and paused for at least two
seconds. Then each client sent one GET per wave for 20 waves.
**All 90,000 measured GETs passed.** Every server answered a separate
fresh GET after the last recovery sample.

The first four numeric columns show median CPU milliseconds per
second and context switches per second. 1,000 CPU ms/s is one core.
The last four columns are median proportional set size (PSS) in MiB.
Before is immediately before warming the sockets. Time after the
burst starts when the parent observes the client process exit.

| Server | Empty CPU | Switches | Paused CPU | Switches | Before | +1 s | +10 s | +60 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| C# | 0.01 | 0.1 | 165.25 | 10.98 | 13.65 | 27.51 | 36.43 | 34.05 |
| Blood | 5.00 | 123.73 | 5.64 | 123.27 | 13.67 | 15.03 | 15.00 | 14.94 |
| Rattle | 0.00 | 0.0 | 0.23 | 4.49 | 0.64 | 1.03 | 1.02 | 0.90 |
| nginx, one process | 0.00 | 0.0 | 0.00 | 0.00 | 2.04 | 2.07 | 2.07 | 2.07 |
| nginx, four workers | 0.00 | 0.0 | 0.00 | 0.00 | 7.48 | 7.62 | 7.60 | 7.59 |
| nginx, repeat | 0.00 | 0.0 | 0.00 | 0.00 | 7.46 | 7.63 | 7.60 | 7.59 |
| Go | 0.00 | 0.0 | 0.00 | 0.00 | 3.59 | 10.16 | 10.60 | 9.38 |
| Node | 0.05 | 0.1 | 0.76 | 1.50 | 27.54 | 40.20 | 40.20 | 38.29 |
| Kestrel | 1.97 | 1.8 | 313.10 | 18.94 | 30.60 | 43.16 | 42.06 | 39.60 |

[Process clocks](clocks.py) cover CPU on all server threads. We sum
the master and all workers for nginx. Switch counts use the threads
present at both scans with matching IDs and start ticks. They are
lower bounds. Short-lived threads can escape both scans. Zeros are
rounded readings in finite windows.

The nine hosts in each round share their empty window. Bursts run
one at a time. The 60-second observations overlap other hosts and
later rounds. PSS divides shared pages between live processes. One
host exiting can raise a sibling's PSS without a new allocation.
Treat these as process observations, with no inference about leaks,
individual buffer sizes or the separate RSS recovery requirement.
The latest recovery scan started 8.32 ms after its requested time.

## Does the early .NET CPU cost persist?

In a [separate control](settle.jsonl), each fresh .NET process
warmed the same 100 sockets and held them through three consecutive
two-second windows. We omitted the ten-second empty interval.
All 20,000 subsequent GETs passed. The third window used less CPU
than the first in all ten runs.

| Host | 0–2 s | 2–4 s | 4–6 s |
|---|---:|---:|---:|
| C# | 145.332 | 0.000 | 3.770 |
| Kestrel | 338.628 | 16.386 | 13.348 |

Values are medians of five process CPU rates in ms/s for each host.
The early cost changes with time even when the connection count
stays fixed. The first reading cannot estimate sustained idle cost.
The [control](settle.py) does not identify the runtime work involved.

## Who gets a reply after a pause?

Each column shows the median of five trials. First p50 and p99
measure release through the checked reply for the first GET after
the pause. Dispatch p99 stops just before the local write.

The common pause starts after the last warmup reply. Earlier peers
can have waited much longer. For [1,000](quiet1000.jsonl) and
[10,000](quiet10000.jsonl) connections we use 16 parallel warmup
workers and measure every gap from checking the warm reply to starting
the next write. These trials send one measured GET on every socket.
The 100-client runs used serial setup and recorded the common interval.

[Lean](Window.lean) proves the shortest gap must include the common
window, given a shared monotonic clock and correct barriers. Two peers
can still have gaps of 12 and 4 seconds across the same two-second
window. [Replay](report.py) rejects an impossibly short gap. The
argument does not place a packet on the server's clock or certify
the instrumentation.

| Clients | Server | CPU ms/s while paused | Switches/s | Paused PSS MiB | First p50 ms | First p99 ms | Dispatch p99 ms |
|---:|---|---:|---:|---:|---:|---:|---:|
| 100 | C# | 165.25 | 10.98 | 18.92 | 5.79 | 6.11 | 2.05 |
| 100 | Blood | 5.64 | 123.27 | 15.00 | 7.16 | 8.81 | 6.39 |
| 100 | Rattle | 0.23 | 4.49 | 0.98 | 3.73 | 4.98 | 2.82 |
| 100 | nginx | 0.00 | 0.00 | 2.07 | 3.91 | 5.79 | 1.26 |
| 100 | nginx x4 | 0.00 | 0.00 | 7.63 | 4.17 | 6.10 | 3.40 |
| 100 | nginx x4 repeat | 0.00 | 0.00 | 7.63 | 3.43 | 5.00 | 4.60 |
| 100 | Go | 0.00 | 0.00 | 6.99 | 2.91 | 3.60 | 3.07 |
| 100 | Node | 0.76 | 1.50 | 31.08 | 19.71 | 30.61 | 2.34 |
| 100 | Kestrel | 313.10 | 18.94 | 37.95 | 8.90 | 9.05 | 2.71 |
| 1,000 | C# | 195.05 | 7.43 | 57.51 | 64.70 | 76.03 | 49.29 |
| 1,000 | Blood | Worker limit | — | — | — | — | — |
| 1,000 | Rattle | 0.16 | 3.49 | 1.55 | 34.64 | 38.66 | 32.95 |
| 1,000 | nginx | 0.00 | 0.00 | 3.20 | 35.84 | 39.02 | 34.15 |
| 1,000 | nginx x4 | 0.00 | 0.00 | 8.66 | 42.36 | 47.94 | 38.08 |
| 1,000 | nginx x4 repeat | 0.00 | 0.00 | 8.64 | 41.67 | 46.13 | 39.77 |
| 1,000 | Go | 0.01 | 0.49 | 27.47 | 76.36 | 110.32 | 76.41 |
| 1,000 | Node | 3.21 | 0.50 | 66.78 | 133.94 | 226.85 | 31.99 |
| 1,000 | Kestrel | 346.59 | 9.98 | 71.18 | 91.63 | 110.47 | 48.55 |
| 10,000 | C# | 169.96 | 14.91 | 265.93 | 273.04 | 286.90 | 260.26 |
| 10,000 | Blood | Worker limit | — | — | — | — | — |
| 10,000 | Rattle | 0.28 | 3.47 | 2.95 | 178.76 | 248.91 | 149.61 |
| 10,000 | nginx | 0.00 | 0.00 | 10.89 | 160.16 | 288.86 | 139.48 |
| 10,000 | nginx x4 | 0.00 | 0.00 | 25.76 | 226.05 | 278.42 | 209.62 |
| 10,000 | nginx x4 repeat | 0.00 | 0.00 | 25.75 | 325.14 | 342.40 | 312.05 |
| 10,000 | Go | 0.00 | 0.00 | 198.39 | 312.14 | 322.75 | 299.23 |
| 10,000 | Node | 0.60 | 0.50 | 174.37 | 556.27 | 908.68 | 278.13 |
| 10,000 | Kestrel | 663.02 | 15.39 | 180.63 | 1101.97 | 1225.08 | 411.00 |

Across the largest runs the longest recorded warm-to-write gap
was 7.35 seconds on C#, 6.77 on Kestrel and 3.37 on Rattle. All
three shared a nominal two-second pause with their own peers.
The p99 times above include client dispatch. The two identical
four-worker nginx series differed by 64 ms at p99. Treat small
comparative differences cautiously.

## What can we compare?

* Five rounds per size, with two entries for the same four-worker
  nginx build. Every size uses a fresh process. The old Blood listener
  assigned one worker to each connection, excluding 1,000 and 10,000.
  nginx uses 12,000 connection records per
  worker for the largest run. Other settings match [active](../active/).
* A [Go client](../active/main.go) checks status, length and all three
  bytes. No retries or replacements. Release to checked reply includes
  client scheduling. The trial files retain quantiles
  for dispatch, write duration and the full exchange, both for the
  first wave and for the entire trial. Subtracting p99 values would mix different requests.
* The parent samples memory before warmup, after it, after the pause,
  while waiting at roughly 25 ms intervals and at completion with
  sockets open. A brief peak can fall between samples. CPU per GET
  sums server process clocks from go through done, including the time
  the client prepares the wave. Shared four-CPU quota, runtime startup,
  local loopback and short bursts limit performance conclusions.
* Observer `admission_gap_reviewer` independently replayed the 100-client
  trials from an archive of ffe123ec. A shortened quiet interval failed
  replay. A first wave lasting longer than the trial escaped. The new
  check reserves time for each subsequent wave and catches a one-tick
  violation. Summary replay cannot reconstruct discarded peer timestamps.

## Reproduce

From the repository root with the [toolchains](../../../docs/guide.md)
installed, replay requires no server processes.

```sh
source env.sh
i=bench/scale/idle
m=bench.scale.idle
python -m "$m.report" "$i/quiet100.jsonl" "$i/quiet1000.jsonl" "$i/quiet10000.jsonl"
python -m "$m.settle" --read "$i/settle.jsonl"
python -m unittest "$m.test_report" "$m.test_clocks" bench.scale.active.test_active
(cd bench/scale/active && go test main.go main_test.go)
lean -DwarningAsError=true "$i/Window.lean"
```

Use the [active build commands](../active/#reproduce) through the
native store build. We reused the same [server binaries](../active/artifacts.sha256)
from e31d13b8. The 100-client run used the serial client at b3d009e6,
the larger sizes used the parallel option at ffe123ec. Linux x86-64
with a 16,384 file descriptor limit. This host denied network
namespace creation. We omitted the launcher and used ephemeral ports.

```sh
for n in 100 1000 10000; do
  python tools/netns.py python -m "$m.run" --nginx "$job/nginx-build/objs/nginx" --go-origin "$job/go-origin" --size "$n" > "$job/quiet$n.jsonl"
done
python tools/netns.py python -m "$m.settle" --nginx "$job/nginx-build/objs/nginx" --go-origin "$job/go-origin" > "$job/settle.jsonl"
```

Omit `--size` to interleave all three sizes within each round. We
ran the sizes separately. The first 1,000-client trials overlapped
the last 100-client recovery windows. The fresh GETs after those
windows can overlap traffic on another host.
