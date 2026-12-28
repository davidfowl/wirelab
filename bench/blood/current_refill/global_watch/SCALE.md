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

## Where would the floating worker have to improve?

[One offline check](margin.py) applies both existing comparisons
to the **same pinned four-watch floating binary**. It cannot take
the two-watch win in one case and four-watch wins in another.
It retains the fixed, single-watch and shipping comparisons and
calls the original validators, including the partition proof.
It opens no sockets. It covers the original floating build only.

The hardest throughput case in these files is concentrated demand.
With all other measurements fixed, it would take a little over
20.7% more throughput uniformly across the five forward rounds to
clear both throughput tests there. Spread already clears both
throughput tests against Hyper in each complete order. That gain
costs CPU. Median paired CPU per GET exceeds Hyper by 21% and 36%
respectively. In the 100-client forward case, Blood used 37% more
server cores while spending 68% more CPU per GET. Sending more
workers alone does not address that cost.

Each cell below is forward / full reverse repeat for skew and
forward / reverse for all-active. Ratios are medians of same-round
Blood divided by Hyper. Rate above one favors Blood. Smaller CPU,
dispatch, exchange and sampled peak PSS ratios favor Blood.
Estimated cores are server process CPU divided by client elapsed
time. Dispatch measures release to send start. Exchange includes
driver scheduling through reply verification. Low component p99
values can coexist with lower throughput.

| Demand | Rate wins | Rate | CPU/GET | Cores | Dispatch p99 | Exchange p99 | Peak PSS |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 100 active | 0/3, 2/3 | 0.862 / 1.000 | 1.683 / 1.184 | 1.372 / 1.184 | 1.175 / 1.540 | 0.881 / 1.576 | 1.084 / 1.178 |
| 1,000 active | 2/3, 1/3 | 1.055 / 0.940 | 0.928 / 1.088 | 1.024 / 0.938 | 0.864 / 0.590 | 0.829 / 0.796 | 0.314 / 0.320 |
| 100 of 1,000 concentrated | 2/5, 1/5 | 0.828 / 0.904 | 1.208 / 1.000 | 1.001 / 0.912 | 0.448 / 0.991 | 0.986 / 0.723 | 0.259 / 0.261 |
| 100 of 1,000 spread | 5/5, 3/5 | 1.093 / 1.055 | 1.209 / 1.357 | 1.322 / 1.333 | 0.637 / 1.706 | 0.696 / 1.136 | 0.265 / 0.266 |

The printed boundary is the larger of the ratio of standalone
medians and the median paired ratio, both Hyper over Blood.
Multiplying all Blood rates by a factor strictly above it clears
both throughput conditions because round counts are odd. It is
a sensitivity calculation with all other rows frozen. No forecast
or change to the original gates follows from it. The decision
uses unrounded rates, so displayed ties can be misleading.

Use [the pinned Python modules](README.md#repeat-the-worker-and-demand-comparisons)
and source env.sh. The first reverse order still fails its ownership
snapshot. It is a separate rejected order. The complete repeat
also exits 1 because the historical gates fail. The [tests](test_margin.py)
keep both outcomes and reject candidate substitution, changing
winners, ties, missing rounds and a CPU regression in a control arm.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
python -B -m unittest "$m.test_margin" "$m.test_scale"
python -B -m "$m.margin" "$d/floating-scale.jsonl" "$d/floating-hot.jsonl" \
  "$d/floating-scale-reverse.jsonl" "$d/floating-hot-miss.jsonl"
python -B -m "$m.margin" "$d/floating-scale.jsonl" "$d/floating-hot.jsonl" \
  "$d/floating-scale-reverse.jsonl" "$d/floating-hot-repeat.jsonl"
```
