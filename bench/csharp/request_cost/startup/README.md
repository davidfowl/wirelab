# Does the buffered slowdown repeat in isolation?

The [fixed-read change](../buffered_clock) removed one clock sample in a streaming method. Buffered requests never call it, yet their CPU cost rose in seven of eight groups when we included every trial. The buffered handler and three streaming read sizes shared one process. Did the buffered workload slow down on its own?

**We could not reproduce a consistent buffered CPU increase.** In isolation the median change switched sign. In mixed runs a slowdown larger than both repeat gaps appeared in two of eight groups at most. The [threshold](https://github.com/davidfowl/wirelab/issues/34#issuecomment-8054108914) was six. These results leave room for smaller effects.

## Buffered requests only

The [3,072 measured intervals](samples.csv) come from 64 launches, including 1,024 streaming intervals in mixed processes. The comparison below uses only buffered intervals. CPU and repeat gaps are medians across eight groups in µs per request. A negative change means the candidate used more CPU.

| Workload | Trials | Parent − candidate | Candidate repeat gap | Parent repeat gap | Slower groups | Slower by more than both gaps |
|---|---|---:|---:|---:|---:|---:|
| Isolated | 1–8 | −4.321 | 10.396 | 4.615 | 5/8 | 1/8 |
| Isolated | 21–32 | +2.316 | 6.748 | 13.103 | 3/8 | 1/8 |
| Mixed | 1–8 | −3.399 | 14.130 | 8.113 | 5/8 | 1/8 |
| Mixed | 21–32 | −0.756 | 3.809 | 2.367 | 4/8 | 2/8 |

Each buffered interval allocated **66,396.5 managed bytes per request** on the serving thread in both builds. Gen 0/1/2 collection counts per revision in each workload were 512/16/0 early and 784/0/0 late. Equal counts leave room for different pause durations. The [analysis](analyze.py) prints the totals.

**The late window still included compilation.** Across the 192 late isolated buffered intervals per revision the runtime reported 3,627 methods compiled on the parent and 3,485 on the candidate. Late mixed buffered intervals recorded 206 and 300. The mixed process spends additional time in the streaming handler outside those intervals. These counts do not identify which methods compiled or attribute CPU to the clock check. A fixed number of warmup requests gives no guarantee that compilation is over.

This was one run on a shared Linux x64 host with a four-CPU quota, AMD EPYC 9V74, SDK 11.0.101 and runtime 11.0.1. We ran no competing project builds, server gates or load tests during measurement. The [original small-response comparison](https://github.com/davidfowl/wirelab/issues/5) remains a separate question.

| Release build | SHA-256 |
|---|---|
| Shared probe | `80323ea06f8b84cadf6686d24997693842476a54f0e6f5b120cadc5ea81bd74f` |
| Parent Http11.dll | `4f306c22f367bc9ea8082f5d494256a408b61c89c3991352f64bb90b9fe8ee4c` |
| Candidate Http11.dll | `c7d7cae306f94a46fa5b79089eef43939b78bbda7076a24cc7be942a3a1055bb` |

## Design

The [plan for #34](https://github.com/davidfowl/wirelab/issues/34#issuecomment-8054108914) was recorded before timing. Compare the [parent](https://github.com/davidfowl/wirelab/commit/777702dfa61f4d77df6a23348608071fd8934ed9) and [candidate](https://github.com/davidfowl/wirelab/commit/9426e139bf272a767189a815407d3717553ac328) at default tiering. The probe sends the same 64 KiB fixed-length upload 16 times per in-memory connection and validates every response. In isolation it runs only the buffered handler. In mixed processes it alternates the order of buffered and 256-byte streaming intervals on every trial.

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
