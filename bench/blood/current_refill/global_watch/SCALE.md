# Does a shared queue still scale after admission changes?

Compare the corrected listener with one, two and four watches. Keep
eight Blood workers and 512 or 1,024 total slots. Require all 20 waves
to finish on the same 100 or 1,000 warmed connections with checked
status, framing and body. Measure scheduling before send separately
from exchange through reply verification. Track CPU and end PSS as
well as the rate of checked replies.

Preserve the [previous comparison](../queue_trial.py) against both
shipping Blood and one inherited watch. For each size and CPU count,
both multiple-watch variants must improve median rate and exchange
p99 without increasing median CPU per GET. For a Hyper throughput win
require the **same variant** to beat Hyper on median throughput and
in a majority of paired rounds, separately in each direction. Never
choose the winner separately for each size or CPU count. A win in the
default comparison covers only the tested four-CPU configuration.
The CPU sweep is a separate check. These gates do not qualify the
full-listener admission policy or establish sustained capacity.

## Run

Use the [pinned driver and comparison builds](../#replay-and-reproduce-the-watch-comparisons).
Set `out` to the directory containing `active` and `stores/shipping`.
Set `nginx`, `hyper` and `candidate` to the binary paths. Supply the
expected digest of the reviewed candidate as `pin`. The other hashes
are fixed in [share.py](../share.py). Use isolated loopback or the
exclusive host timing lock if namespaces are unavailable.

```bash
source env.sh
m=bench.blood.current_refill.global_watch
python -B -m unittest "$m.test_scale"
taskset -c 0-3 python tools/netns.py python -B -m "$m.scale" "$out/scale.jsonl" \
  --sha256 "$pin" --capture "$out" "$nginx" "$hyper" "$candidate"
python -B -m "$m.scale" "$out/scale.jsonl" --sha256 "$pin"
```

The last command replays without sockets. For independent reproduction
append `--reverse` to both commands and use another destination. For
the separate CPU sweep use new files and add `--cpu-sweep` to capture
and replay. Each direction uses three rounds. The two directions together
place each of six arms in every position and immediately after every
other arm once per case. Preserve exit 1 for misses. Incomplete trials
preclude an overall comparison. Each file records a single direction.
Once both are available check the same candidate and watch count in
both orders with one offline command. Append `--cpu-sweep` for the
sweep files.

```bash
python -B -m "$m.scale" "$out/scale.jsonl" --sha256 "$pin" --pair "$out/reverse.jsonl"
```

## Interpretation

The default run uses CPUs 0–3. The sweep checks 1,000 clients on
the first one, two and four CPUs. Driver and servers share that set.
GOMAXPROCS and TOKIO_WORKER_THREADS follow its size. nginx stays at
four workers. These results include client contention. They cannot
isolate server-only core scaling. Compare rates and the paired ratios
to Hyper at each width. Three pairs in one direction can be noisy.

Every arm uses the [active workload](../../../scale/active/). Server
process CPU divided by the driver's wall interval estimates busy
cores. The intervals differ slightly. Exchange p99 includes time
waiting on the client. Release p99 is measured directly. Adding
the two component percentiles would mix different clients. Sampled
peak PSS includes the warm and end readings, can miss short peaks
and excludes kernel socket memory. Rows retain the per-wave overlap
and timing summaries. Blood reports nonempty watch occupancy before
timing, checked against [Queue.lean](../Queue.lean). No watch may
exceed its equal share of the slots. Uneven partitions are preserved.
The benchmark measures the full application including the storage
path. nginx serves a file, the others use in-memory stores.
