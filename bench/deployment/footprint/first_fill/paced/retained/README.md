# What stays resident between groups of 1,000 connections?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Captures](trials.jsonl) · [Runner](run.py) · [Recount](report.py)

**One group understated the memory cost.** Stock Native AOT grew
from 14.99–16.49 MiB at the end of group one to 39.36–41.52 MiB
after group three. All four stock readings stayed within 0.01 MiB
of that last value through two seconds of silence. nginx stayed
near 8.8 MiB. Closing the peers also left the stock process above
40 MiB at the immediate drained sample.

The experimental inline read reduced group-three memory in all
four comparisons. Even the smallest inline result exceeded 31 MiB.
For capacity planning, use ordinary process measurements across
repeated groups. A forced collection would hide most of this cost.

| Senders | Server | Run | Idle | Group 1 | Group 2 | Group 3 | Quiet | Drained | CPU µs/GET server / client | Late / 288 |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | Stock | 1 | 4.46 | 15.00 | 33.53 | 40.12 | 40.12 | 40.12 | 13.18 / 14.86 | 2 |
| 4 | Stock | 2 | 4.53 | 15.14 | 35.74 | 41.52 | 41.52 | 41.52 | 14.30 / 15.62 | 10 |
| 4 | Inline | 1 | 4.48 | 14.38 | 28.62 | 32.33 | 32.33 | 33.53 | 13.50 / 15.48 | 10 |
| 4 | Inline | 2 | 4.43 | 14.41 | 34.11 | 34.38 | 34.38 | 34.40 | 15.73 / 17.33 | 19 |
| 4 | nginx | 1 | 8.18 | 8.79 | 8.80 | 8.79 | 8.79 | 8.81 | 28.49 / 24.54 | 57 |
| 4 | nginx | 2 | 8.17 | 8.77 | 8.80 | 8.80 | 8.78 | 8.79 | 28.38 / 23.92 | 52 |
| 1,000 | Stock | 1 | 4.63 | 16.49 | 35.13 | 41.47 | 41.47 | 41.47 | 16.27 / 22.29 | 25 |
| 1,000 | Stock | 2 | 4.57 | 14.99 | 36.24 | 39.36 | 39.36 | 40.64 | 22.49 / 26.10 | 34 |
| 1,000 | Inline | 1 | 4.60 | 14.52 | 34.80 | 37.70 | 37.70 | 37.70 | 13.62 / 20.20 | 9 |
| 1,000 | Inline | 2 | 4.47 | 14.49 | 29.07 | 31.77 | 31.76 | 33.02 | 16.29 / 23.70 | 33 |
| 1,000 | nginx | 1 | 8.19 | 8.80 | 8.81 | 8.82 | 8.82 | 8.82 | 32.46 / 28.92 | 17 |
| 1,000 | nginx | 2 | 8.15 | 8.78 | 8.79 | 8.79 | 8.79 | 8.80 | 35.77 / 33.01 | 47 |

Memory is Linux PSS in MiB. Each row is a separate start. Late means a
wave finished more than 50 ms after its scheduled start, including
any delay inherited from the previous wave. The last two columns
cover all three groups. These runs measure retention. They cannot
replace the [paired CPU comparison](../), where inline missed the
four-sender gate by 1.43%. Its three proof gaps are still open.

**All 5,760,000 measured replies passed**, including 3,456,000 in
ordinary runs and 2,304,000 in the separate probes. Another 60,000
warmups and 60,000 post-sample GETs passed. Three groups cannot
establish a leak or a steady state.

## What did the probes measure?

Each arrow runs from quiet to after diagnostic collection with
the same 1,000 sockets established. All eight probes went from
zero to two Gen 2 collections. Stock managed estimates converged
to **3.00–3.11 MiB** and process PSS to **7.60–10.55 MiB**.
The larger quiet footprint includes memory the runtime can return.
These numbers give no deadline for normal recovery. Forcing GC in
the request path would introduce pauses we have not budgeted.

| Senders | Probe | Run | PSS MiB | Managed estimate MiB | Last committed MiB |
| ---: | --- | ---: | ---: | ---: | ---: |
| 4 | Stock | 1 | 41.19 → 10.55 | 9.67 → 3.04 | 36.93 → 6.06 |
| 4 | Stock | 2 | 36.81 → 9.87 | 27.64 → 3.00 | 32.55 → 5.39 |
| 4 | Inline | 1 | 36.29 → 8.39 | 17.61 → 2.97 | 32.18 → 4.00 |
| 4 | Inline | 2 | 31.77 → 9.18 | 25.81 → 2.96 | 25.30 → 4.80 |
| 1,000 | Stock | 1 | 42.22 → 7.60 | 9.85 → 3.04 | 37.93 → 3.08 |
| 1,000 | Stock | 2 | 42.04 → 8.92 | 15.58 → 3.11 | 37.55 → 4.24 |
| 1,000 | Inline | 1 | 31.15 → 8.63 | 25.19 → 2.99 | 25.74 → 4.23 |
| 1,000 | Inline | 2 | 32.89 → 8.23 | 26.84 → 2.98 | 25.49 → 3.80 |

The [diagnostic build](../../../counters.patch) uses server GC and four
processors. It records cumulative allocation, estimated managed bytes
(`GC.GetTotalMemory(false)`), committed bytes at the **last** collection
and overlapping generation counts. The estimate may include unreachable
objects. The committed count can be stale. The probe runs two blocking,
aggressive Gen 2 collections with a wait for finalizers between them.
This adds time and changes the runtime's behavior.

PSS counts resident process pages with a proportional share of shared
pages. It includes native memory and resident GC pages. Adding the
managed estimate to PSS would double count memory. Socket buffers in the
kernel fall outside PSS. These samples cannot identify individual AOT
objects or peak memory. The earlier [JIT object walk](../../../idle/)
covers a separate build.

## How to repeat the experiment

Use the [paced build commands](../#reproduce) through `paced/client.sh`.
This capture reused those exact binaries, including the client. Use a
fresh file for each new capture. Replay the checked-in measurements with
the first three commands.

```bash
source env.sh
trial=bench.deployment.footprint.first_fill.paced.retained
python -B -m "$trial.report"
python -B -m unittest "$trial.test_report"
# New run with the parent build in $out, Linux x64, CPUs 0–4 available
export DOTNET_PROCESSOR_COUNT=4
capture=$(mktemp -d)
taskset -c 0-3 python -B -m "$trial.run" "$out" "$capture/trials.jsonl"
python -B -m "$trial.report" "$capture"
```

1. For each sender count launch stock Native AOT, experimental inline,
   four-worker nginx and both AOT probes. Repeat in reverse order with
   fresh processes. Include the nginx master and workers. Check process
   identity after each group. Use the same three-byte stored value.
2. Connect 1,000 peers, warm each once and target 96 waves at 50 ms
   intervals. Four senders take 250 peers each or 1,000 senders take
   one each. Check CPU placement live, host on 0–3, Go client on 4.
   The archive keeps wave timing and separate process CPU, omitting
   per-GET traces, CPU placement and shared cgroup counters.
3. Sample with all sockets established after warmup and after the
   measured waves. For group three, wait another two seconds and sample
   again. Only the probes collect and resample. Then the
   [patched client](../../../conserve/lanes.patch) checks a final GET
   on every original socket. Each socket sees 98 requests, below the
   limit of 100. No redials.
4. Wait until only the listener remains in the server-owned TCP table.
   Take the drained sample and begin the next group in the same process.
   Pending application cleanup may still be running.

The [Lean replay](../Waves.lean) checks wave timing arithmetic. The
[tests](test_report.py) reject incomplete groups, missing replies,
inconsistent counters and duplicate wave sequences. The collector,
process clocks, socket observations and client checks remain trusted.
