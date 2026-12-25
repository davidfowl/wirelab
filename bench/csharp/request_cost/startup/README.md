# Does the buffered slowdown repeat in isolation?

The [fixed-read change](../buffered_clock) removed one clock sample in a streaming method. Buffered requests never call it, yet their CPU cost rose in seven of eight groups when we included every trial. All four handlers shared one process. Did the buffered workload slow down on its own?

## Design

The [plan for #34](https://github.com/davidfowl/http11/issues/34#issuecomment-8054108914) was recorded before timing. Compare the [parent](https://github.com/davidfowl/http11/commit/777702dfa61f4d77df6a23348608071fd8934ed9) and [candidate](https://github.com/davidfowl/http11/commit/9426e139bf272a767189a815407d3717553ac328) at default tiering. The probe sends the same 64 KiB fixed-length upload 16 times per in-memory connection and validates every response. In isolation it runs only the buffered handler. In mixed processes it alternates the order of buffered and 256-byte streaming intervals on every trial.

Each process warms up with 256 requests per enabled handler, then runs 32 trials of 1,024 requests per handler. Each of eight groups launches two copies of each build per workload. Rotate launch positions within each workload and alternate which workload goes first. Keep the early window at trials 1–8 and the late window at 21–32. Each launch contributes its median buffered process CPU time per request in that window.

Average the two launch medians for each build and subtract the candidate from the parent. Negative values indicate more CPU in the candidate. A group counts toward an increase only when its magnitude exceeds **both** absolute gaps between launches of the same binary. Six of eight such groups constitute a repeated increase in that window. The gaps measure observed variation. They provide no statistical confidence level.

## Reproduce

From the repository root with the pinned history available, run the first two Python commands to test the analysis and read the checked-in data. Run the last two on an otherwise idle host to build and measure again. The output directory must be new.

```sh
source env.sh
probe=bench/csharp/request_cost/startup
python "$probe/test_report.py"
python "$probe/analyze.py"
python "$probe/measure.py" --measure ../scratch/startup-run
python "$probe/analyze.py" ../scratch/startup-run/samples.csv
```

[Measurement](measure.py) reuses the [probe preparation](../pulls/measure.py) and [build and launch checks](../run.py). One probe executable runs both libraries. [Analysis](analyze.py) validates the launch balance, trial order, counters and sample count before computing the comparisons. The controls reject missing or extra intervals, switched order and a missing repeat.

CPU covers the process. Managed allocations cover the current thread. Collection, pause and JIT counters cover the same intervals and may overlap. There are no observations during warmup or between intervals. Early trials describe behavior after a short warmup. Process launch time, TCP costs and deployed request latency remain separate questions.
