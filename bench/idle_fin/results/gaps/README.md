[Idle experiments](../..) / [#146](https://github.com/davidfowl/wirelab/issues/146)

# What does a pause between requests cost?

**Keep the current short receive for now.** For ordinary unfragmented requests on the default native Rattle hello server, budget one initial timed receive and at most one expiry of that short timer per empty head. A prompt request can finish in one read. After the short timer expires, wait on readiness using the time left on the original head deadline. Reject a repeating short timer. Preserve zero polls on the 64 prompt GET control and on already buffered successors. Signals, errors, very long deadlines and multi-read heads have [separate rules](../../../../tests/library/IDLE-FIN.md).

This is a local decision about calls and wakeups. It leaves a measurable cost for quiet workloads. Returning to the original long socket timeout failed five of six late proxy POSTs in this replay. Polling first would add a syscall to every prompt GET. Before making the choice permanent, [#9](https://github.com/davidfowl/wirelab/issues/9) needs the intended deployment's distribution of reuse intervals and CPU and tail latency budgets.

### What did the worker do?

[Three cycles per executable](gap_trace.jsonl), one connection per process. We timed each gap from the previous complete reply to the next send on the client. A worker's wait starts at a different event.

| Native hello | 21 reuse attempts | Receive timer settings | Read attempts | Polls |
| --- | --- | ---: | ---: | ---: |
| Original | All direct | 21 | 21 | 0 |
| Poll first | All polled | 21 | 21 | 21 |
| Short receive | 12 direct, 9 after a timeout | 30 | 30 | 9 |

At 0, 40, 90 and 100 ms the short build took the direct path each time. At 110, 160 and 300 ms every short timer expired. An [independent replay](review.jsonl) from a separate checkout at 37a5a1d agreed. In the [ordered check](short_check.jsonl) one 100 ms target took 115.4902 ms and used the fallback. The other two took about 100.17 ms and went directly through. A [second ordered run](short_replay.jsonl) had 12 direct reads and nine fallbacks. No exact client-side cutoff follows.

**Call-count crossover.** Counting just these three kinds of syscall, polling first costs three per request. The short path costs two plus three times the fraction of gaps that expire the timer. They tie at one in three. At nine expiries in 21 requests the short build took 69 calls against 63. These calls have different CPU costs.

Review found that counting alone accepted an incorrectly ordered wait and the wrong timer duration. [Strict mode](../../gap_trace.py) checks the initial 100 ms arm and the sequence through a successful read, requires witnesses of both paths and allows either around the boundary. [Controls](../../test_gap_trace.py) include a repeated timer and duplicate polling. The [compiled checks](../../../../evidence/REFILL.md#can-a-short-receive-extend-the-head-deadline) separately rejected the stale clock and reversed decision on the same reader. They do not predict the time Linux wakes a worker.

### How much did the process spend?

Linux x86-64, four CPUs of quota, other jobs including loopback tests shared the host. No increase in the cgroup throttle count. [Different CPUs](cpu4.jsonl) ran before [shared CPU](cpu2.jsonl). Each placement used all six permutations of the three builds. Each process warmed up six persistent connections with three GETs each, then ran four cycles of seven gaps per connection. All 168 timed GETs per process returned the expected 200 and exact body. A final GET and EOF on every socket checked reuse outside the counters.

| Client / server CPU | Build | Server µs/GET | Switches/GET | Client p99 ms | Send lateness p99 ms | RSS KiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 2 / 4 | Original | 177.5 | 1.20 | 3.76 | 11.77 | 1,142 |
| 2 / 4 | Poll first | 132.5 | 1.20 | 4.36 | 11.85 | 1,108 |
| 2 / 4 | Short | 184.9 | 1.65 | 3.88 | 13.17 | 1,156 |
| 2 / 2 | Original | 95.7 | 1.32 | 4.61 | 14.48 | 1,122 |
| 2 / 2 | Poll first | 71.7 | 1.34 | 2.23 | 9.24 | 1,130 |
| 2 / 2 | Short | 142.2 | 1.80 | 3.82 | 22.03 | 1,134 |

Cells are medians over six processes. The short build used more CPU than poll-first in five of six separate-CPU blocks and three of six shared-CPU blocks. It recorded more context switches in **all twelve**. At the 300 ms target on separate CPUs we saw 2.50 switches per GET against 1.50 on both alternatives. At 40 ms the three values were 1.06, 1.04 and 1.04. Repeating a 100 ms wake throughout the 300 ms gap would cost more.

The [driver](../../gaps.py) uses a single client thread. Each connection has its own due time relative to its previous reply. Lateness includes time spent servicing the other five connections and sampling counters. Latency starts just before sending and ends after verifying the body. We take nearest-rank p99 within each process. Whole-process CPU and thread switches include waiting, listener activity and settling. RSS is one sample before close. Counts can straddle a round boundary. These intentionally paced requests cannot measure peak throughput.

### Did connections still work?

The Go 1.27.5 proxy [first order](proxy.jsonl) and [reverse order](proxy-reversed.jsonl) both exited nonzero. The original produced five 502s across six late POSTs. The short build completed six of six using fresh sockets. All four early attempts reused the upstream. [Direct checks](reuse.jsonl) on the same three application builds as [#131](../../../../tests/library/IDLE-FIN.md#one-short-receive-before-poll) recorded a C# reset after a send at +118.29 ms. There were no server markers to establish the ordering from [#137](../../../../tests/server/idle_reuse). [The repeat](reuse-repeat.jsonl) passed all 24 trials with affinity restricted to CPUs 0, 1 and 3. Both runs saw native Rattle EOF before every late reuse attempt.

### Reproduce

Use the [three pinned executables and Go proxy](../../README.md#can-we-remove-the-extra-poll-for-prompt-requests) from the repository root. Substitute two available CPUs. Run tracing separately from the timed comparisons.

```sh
source env.sh
python -m unittest bench.idle_fin.test_gap_report bench.idle_fin.test_gap_trace
python -m bench.idle_fin.calls "$original" "$poll" "$prompt"
python -m bench.idle_fin.gap_trace "$original" "$poll" "$prompt"
python -m bench.idle_fin.gap_trace --check-short "$prompt"
for cpu in 4 2; do
  taskset -c 2 python -m bench.idle_fin.gaps --original "$original" --poll "$poll" \
    --short "$prompt" --server-cpu "$cpu" > "cpu$cpu.jsonl"
done
python -m bench.idle_fin.gap_report cpu4.jsonl cpu2.jsonl
python -m tests.library.idle_fin --runs 4 --reuse
taskset -c 0,1,3 python -m tests.library.idle_fin --runs 4 --reuse
python -m bench.idle_fin.proxy "$out/proxy" "$original" "$prompt"
python -m bench.idle_fin.proxy "$out/proxy" "$prompt" "$original"
```
