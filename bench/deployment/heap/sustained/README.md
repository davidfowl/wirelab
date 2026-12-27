# Rent C# buffers when the socket becomes ready

[Follow-up measuring a single receive on warm sockets](receive/)

[Memory #296](https://github.com/davidfowl/wirelab/issues/296) ·
[CPU #295](https://github.com/davidfowl/wirelab/issues/295) ·
[Reader](../../../../src/csharp/Wire.cs) · [Initial heap investigation](../)

**The listener now returns three buffers when an idle read suspends.**
The decision favors lower retained memory. In this run server CPU per GET
increased **2.7%** over the mean of two unchanged controls. Median
cohort p99 rose to 70.65 ms. These remain open performance costs.

## What can return to the pool?

[Wire.Fill](../../../../src/csharp/Wire.cs) first serves any unread suffix
(RFC 9112 §9.3). A listener waiting for a new request starts a zero-byte
read on its NetworkStream or WatchedStream. If it suspends, the previous
response write has completed and the connection can return its receive
array, partial-line scratch and [response staging array](../../../../src/csharp/ResponseBuffer.cs)
to the shared byte pool with clearing requested. An immediate completion
keeps the arrays for reuse. Borrowed streams and active uploads skip the
probe. Application-owned response data keeps its existing lifetime.

A zero result on an empty destination tells us nothing about EOF.
ReadWindow rents on the first positive-size operation, which can itself
observe EOF. Cancellation while parked needs no rent unless retirement
finds queued input and issues its final read under the original deadline.
This differs from the [first prototype](../), which rented on construction
and again on every cancelled suspended wait.

The [lease audit](audit.py) substitutes a counting wrapper around the
real pool in a disposable build. Both listener modes gave the same counts.

| Single connection | Held | Cumulative rents | Cumulative returns |
|---|---:|---:|---:|
| Connected, no bytes | 0 | 0 | 0 |
| First byte of a split GET | 2 | 2 | 0 |
| Waiting after that response | 0 | 3 | 3 |
| Waiting after another GET | 0 | 5 | 5 |
| Cancel and drain | 0 | 5 | 5 |

The wrapper checks identity and rejects missing clear requests. It always
clears arrays itself, including in the altered build. This checks the
server's request to clear. The runtime's pool implementation is trusted.

[Lean](Ready.lean) checks that a successful empty receive leaves the
watcher's full-window hint set. Even if it used the only reported event,
the next uncancelled read tries the socket. It also checks the lease plan
for any suffix, initial leases and cancellation point. Controls drop the
hint, skip a rescue rent or release before write completion. The model
assumes exclusive access, successful pool operations, non-consuming
readiness and a completed previous write. The [compiled tests](run.py)
exercise actual sockets separately. Neither proves kernel scheduling.

## Cost of returning buffers

[Active records](trials.jsonl) · [Idle records](idle.jsonl) · [Report](report.py)

| Build | CPU µs/GET | GET/s | Release p99 ms | Dispatch p99 ms | Exchange p99 ms | Last reply MiB PSS | Closed + 1 s MiB PSS |
|---|---:|---:|---:|---:|---:|---:|---:|
| Stock | 30.59 | 54,262 | 36.07 | 15.72 | 27.09 | 99.38 | 97.23 |
| Lazy | 31.47 | 41,575 | 70.65 | 22.01 | 58.91 | 78.23 | 75.69 |
| Same stock again | 30.70 | 53,922 | 43.88 | 15.05 | 34.02 | 99.41 | 99.51 |

CPU here is total server process CPU divided by total checked timed GETs.
Other columns give medians of nine cohorts per build. The median individual
CPU result was 25.92 µs for lazy versus 26.88 and 26.65 µs. The total
captures the cost of the expensive first cohorts.

| CPU per GET | Stock µs | Lazy µs | Repeat µs | Lazy vs control mean |
|---|---:|---:|---:|---:|
| First cohort per process | 45.05 | 51.08 | 44.28 | +14.3% |
| Second and third | 23.36 | 21.67 | 23.90 | −8.3% |
| All | 30.59 | 31.47 | 30.70 | +2.7% |

The per-round CPU ratios were 0.972, 0.943 and 1.164. The direction
changed across rounds. Latency includes dispatch from the client barrier
to write start and exchange from write start to verified reply. Both
increased in these medians. Separate percentiles do not add, and exchange
still includes client scheduling. The data cannot attribute a precise
cost to clearing, pool traffic or an extra receive.

| Separate quiet launches | Ready MiB PSS | Before first GET | Between GETs |
|---|---:|---:|---:|
| Stock | 32.18 | 45.65 | 57.79 |
| Lazy | 32.33 | 49.58 | 51.20 |
| Same stock again | 32.28 | 57.35 | 68.60 |

Quiet PSS after one reply was lower than both stock launches in all three
rounds. Before the first request, the controls straddled the new reader.
PSS includes runtime memory and shared pages. The lease audit gives the
direct evidence for idle buffer ownership.

## Workload and replay

Linux x64, .NET SDK 11.0.101, runtime 11.0.1, server GC, four CPUs of
shared quota. The baseline used the watcher build from [ad40fd5c](https://github.com/davidfowl/wirelab/tree/ad40fd5c).
The library patch applies to the same C# server inputs at 927f873a.
Each build occupied each position once across three rotations.
Each fresh process served three successive groups of 1,000 connections.
Each socket verified a warmup GET then 96 barriered GETs without redial,
within the 100-request limit. Total timed responses numbered 2,592,000.
The first PUT created the value and subsequent PUTs replaced it. Setup
attempts caught a 201-only assertion, a missing path import and an extra
CRLF in the setup request. The final run started fresh and checked the
three payload bytes on every GET. Quiet launches used the [two-GET
workload](../idle.py) separately. This short, shared-host run cannot
establish sustained throughput or a performance bound.

Replay without starting any servers.

```bash
source env.sh
python -B -m bench.deployment.heap.sustained.report
python -B -m unittest bench.deployment.heap.sustained.test_sustained
lean -DwarningAsError=true bench/deployment/heap/sustained/Ready.lean
```

For fresh trials, use the [deployment build](../../#reproduce-on-linux-x64)
for the supporting binaries in `$out`. Keep it outside the checkout.
Build each store in its own directory. The [audit](audit.py) builds its
own probes and uses ephemeral ports.

```bash
source env.sh
work=$(mktemp -d)
mkdir "$work/stock" "$work/lazy"
git archive ad40fd5c src/csharp comparison/boundary/csharp Directory.Build.props | tar -x -C "$work/stock"
for arm in stock lazy; do
  for file in active rattle rattle.verdict blood nginx native trim self; do
    ln -s "$out/$file" "$work/$arm/$file"
  done
done
dotnet publish "$work/stock/comparison/boundary/csharp" -c Release --disable-build-servers -o "$work/stock/jit"
dotnet publish comparison/boundary/csharp -c Release --disable-build-servers -o "$work/lazy/jit"
measure_reader() {
  taskset -c 0-4 unshare --user --map-root-user --net python tools/netns.py \
    python -B -m bench.deployment.heap.sustained.run "$work/stock" "$work/lazy" "$@"
}
measure_reader "$work/trials.jsonl"
measure_reader "$work/idle.jsonl" --idle
python -B -m bench.deployment.heap.sustained.report "$work"
python tools/netns.py python -B -m bench.deployment.heap.sustained.audit
```
