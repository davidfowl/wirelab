# Do the same request counts imply the same upload workers?

No. The [model](Visits.tla) starts at a quiet sample after nine heads
on workers 1–3. Worker 3 handled both uploads. Another nine heads on
the same listener can produce each of these cumulative readings.

| Heads by index | Uploads by index | New indices | New upload indices |
| --- | --- | ---: | ---: |
| 6, 4, 8, 0 | 0, 0, 4, 0 | 0 | 0 |
| 5, 4, 8, 1 | 0, 0, 4, 0 | 1 | 0 |
| 6, 4, 6, 2 | 0, 0, 3, 1 | 1 | 1 |
| 6, 4, 6, 2 | 0, 1, 2, 1 | 1 | 2 |

In the second row only the quiet query visits worker 4. In the last
two rows even the combined count **at each index** agrees. Worker 2
previously served probes and handles its first upload in the last row.
The [separate upload counters](../visits.patch) distinguish these cases.

## What is checked?

One [graceful listener](https://github.com/davidfowl/wirelab/blob/1779b95c/src/rattle/src/shutdown.rs#L247-L290)
keeps a stable worker index throughout each socket. After all first-period
sockets close, the model explores every second-period assignment across
four workers. A steady GET socket and an active probe socket persist
for two waves. Each wave uses a fresh upload socket and checks an echo
on that socket. The upload worker may repeat. One active probe stands
for the poll sequence in each wave. The last request is
[`/settle?workers`](../capture.py) after the other sockets close.

The [runner](check.py) requires all four witnesses. TLC visited 288
distinct states. Crediting the last echo to another worker still passed
global totals and upload membership in 828 states. Checking per-index
changes caught the error. The [replay](../replay.py) and
[Lean rule](../Roles.lean) use three waves in the actual workload.

```sh
source env.sh
python -B -m bench.soak.rattle.worker_recovery.live_buffer.body_size.workers.model.check
```

This projects successful [upload waves](../../../model/) onto head
admissions and assumes stable counters at quiet reads. Weak fairness
excludes indefinite stuttering in five finite steps. These counts
cannot identify a socket, detect compensating attribution errors,
validate a concurrent scan or establish which worker retained memory.
