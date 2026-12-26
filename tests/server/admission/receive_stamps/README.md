[Connection progress](../../../../spec/CONNECTIONS.md) / [#165](https://github.com/davidfowl/wirelab/issues/165)

# When did the previous reply reach the client?

**All 25 timestamped losses followed a long client sleep.** The first two captures account for 22 of them. On each of those 22 connections the previous reply's receive stamp lay within 1.400 ms of the send attempt. Verification finished within another 3.388 ms. A requested 30 ms sleep then took 205.944–319.406 ms. The next GET encountered EOF. The [worker](../recheck) recorded no events in this experiment. We cannot say when it decided to retire a connection.

The plain driver lost another 11 replies in those two captures. Two clients in the first capture paused only 30.087 and 44.899 ms after verification. Their send attempts were 207.531 and 233.781 ms apart. We have no packet times for those requests or for the historical [#161 losses](../reply_floor). **[#4](https://github.com/davidfowl/wirelab/issues/4) stays open.** All failures and the original 100-tick server policy remain in the comparison.

## How can the same 150 ms look different?

Use the [controls](control.py) with one loopback client, an exact 200 response and no other outstanding request. The [recorded observations](controls.json) are in nanoseconds. Here are elapsed milliseconds from the request attempt, rounded.

| Delay | Last receive stamp | Verified |
|---|---:|---:|
| Hold the read after peeking the complete reply | 0.037 | 151.238 |
| Withhold the whole response until the client reaches its read | 151.364 | 151.678 |
| Deliver all except the final body byte, then delay that byte | 150.550 | 150.707 |

Substituting the prefix stamp for the final read fails [replay](test_report.py). The [reader](stamps.py) asks Linux x86-64 for software timestamps with SO_TIMESTAMPNS_NEW. It saves the timestamp on the last nonempty recvmsg supplying a verified reply. TCP may combine segments. No client attempts the next complete GET until verification, so the read cannot include a later response. The stamp is a receive-path observation, with no claim about an exact wire byte, user-space readiness, FIN or server scheduling.

## Convert clocks before subtracting

For each observed launch we sample monotonic time, realtime and monotonic time again before and after the workload. If a sample is `(a,w,b)`, the offset from monotonic to realtime lies in `[w-b,w-a]`. Intersect both offset intervals, subtract the upper and lower endpoints from the packet stamp in that order, then intersect with the send-to-verification interval. Missing control data, disjoint clock offsets or an empty intersection invalidate the measurement. We assume a constant offset throughout. Two samples cannot exclude a transient wall-clock adjustment. The largest interval width here was 1,563 ns under that assumption.

[Lean](Receive.lean) takes an ordered exchange and an unknown receipt inside those bounds. It proves that the send interval is the sum of time to receipt, time from receipt to verification and time from verification to the next attempt. If even the latest possible receipt precedes the next send by at least 100 ms while the user pause is shorter, the difference must have elapsed before verification. Using the earliest receipt instead can turn 99 ms into 100 ms. The proof leaves socket semantics, clock assumptions, event matching and sampling to the measurement. Replay instantiates the theorem on the largest lower bound for verification delay among replies with a next attempt in each measured run and on every stamped failure.

In the first two captures there were **106 whole-GET intervals** of at least 100 ms from receipt to the next attempt even though the pause after verification was shorter. All those attempts got replies. This count includes unslept first follow-ups. A client interval alone does not prove a server idle interval or the presence of a waiter.

## Paired measurements

The [driver](run.py) keeps the [original threaded workload](../../../library/idle_slots.py). It makes 128 initial requests, attempts 40 follow-ups per connection, and starts one waiter 200 ms after submitting the workers. The first follow-up is immediate. Later attempts follow a requested 30 ms sleep. Split writes put the next request's first byte on the previous write, so the server has a request in progress. Split reply timings begin at the suffix. The stamped driver changes the reader and records timestamps. Both use the ordinary public .NET example with a process meter. Each launch starts a fresh server. Each row combines four launches, with reader order balanced within each write pattern.

| Capture | Writes | Reader | Verified | EOF | Unattempted | Replies/s | p99 pause ms | p99 reply ms | Client / server CPU ms |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| First | Whole | Plain | 20,941 | 2 | 49 | 3,421 | 48.53 | 21.52 | 772 / 547 |
| First | Whole | Stamped | 20,904 | 8 | 80 | 3,087 | 56.26 | 17.32 | 860 / 590 |
| First | Split | Plain | 20,992 | 0 | 0 | 3,332 | 179.39 | 8.04 | 809 / 525 |
| First | Split | Stamped | 20,992 | 0 | 0 | 2,518 | 117.85 | 80.78 | 1,300 / 808 |
| Repeat | Whole | Plain | 20,836 | 9 | 147 | 3,048 | 144.78 | 84.41 | 880 / 639 |
| Repeat | Whole | Stamped | 20,785 | 14 | 193 | 3,011 | 175.93 | 27.92 | 1,042 / 694 |
| Repeat | Split | Plain | 20,992 | 0 | 0 | 3,246 | 58.87 | 19.46 | 913 / 644 |
| Repeat | Split | Stamped | 20,992 | 0 | 0 | 3,115 | 144.53 | 24.57 | 1,013 / 744 |

Rates, p99s and CPU are medians of launch values. Rates divide verified incumbent replies by the server meter window, including deliberate pauses. They describe this workload only. All 32 waiters got replies in 453–1,646 ms. The separate one-second idle admission target applies to idle slots. The median server allocation across groups ranged from 6.30 to 7.41 MB per launch and median peak RSS from 43.62 to 44.88 MB including startup. The meter includes runtime and observation costs.

Client CPU was higher in every stamped group. The observation can change the schedule. Losses clustered in just four launches. The two readers do not provide interchangeable timing histories or independent samples per connection. Linux CPUs 2 and 4 were distinct but shared with other work including a compiler bootstrap. The cgroup throttle count never increased during a run. The [first](first.json) and [repeat](repeat.json) application and library hashes match at 3b15d60. Each capture built its own meter in a temporary directory, with a different hash between captures. Each pair used the same meter.

## Integration capture

At [2cda29a](https://github.com/davidfowl/wirelab/commit/2cda29a) we repeated the 16 launches on CPUs 2 and 4. The application and library source matched 3b15d60. The [three binary hashes](integration.json) differed on this fresh build. We observed zero additional cgroup throttles. All 16 waiters received replies in 138–1,355 ms. These are shared CPUs. Avoid attributing differences between captures to an implementation change.

| Writes | Reader | Verified | EOF | Unattempted | Replies/s | p99 pause ms | p99 reply ms | Client / server CPU ms | Allocated / peak RSS MB |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Whole | Plain | 20,977 | 1 | 14 | 2,733 | 91.63 | 22.12 | 1,159 / 653 | 6.31 / 43.76 |
| Whole | Stamped | 20,898 | 3 | 91 | 2,714 | 99.92 | 50.96 | 1,254 / 767 | 6.31 / 43.68 |
| Split | Plain | 20,992 | 0 | 0 | 3,047 | 61.10 | 42.40 | 1,124 / 669 | 7.40 / 44.77 |
| Split | Stamped | 20,992 | 0 | 0 | 2,829 | 127.91 | 44.10 | 1,148 / 715 | 7.40 / 44.74 |

Take client 8 in `4-ordinary-stamp`. The previous GET and the failed attempt were **265.172 ms apart**. Here is that interval in milliseconds, rounded to six decimal places.

| Part of the interval | Lower bound | Upper bound |
|---|---:|---:|
| Attempt to last receive stamp | 1.280393 | 1.280974 |
| Receive stamp to verified reply | 71.960263 | 71.960844 |
| Verification to next attempt | 191.930905 | 191.930905 |

The upper bound for one of the first two rows pairs with the lower bound for the other. Both use the same unknown receipt time. The requested 30 ms sleep in this pause took 191.924 ms. Across the three stamped losses those sleeps took 158.850–247.630 ms. The single plain loss followed a 48.069 ms pause with 129.518 ms between attempts. Its receipt time remains unknown. All 166 whole GETs with a pause under 100 ms and at least 100 ms since receipt got replies. None of these observations establish when the server closed a connection.

The capture and immediate raw replay both returned 1. Their 16 JSON rows matched byte for byte. We retained [the rows](integration.jsonl) and build hashes. The raw client traces were temporary. Replaying these rows checks the selected observations. To inspect every exchange, keep a new capture as described below.

## Reproduce on Linux x86-64

From the repository root with SDK 11.0.101, Python 3.12 and Lean 4.19.0, check the controls and the [first](first.jsonl), [repeat](repeat.jsonl) and [integration](integration.jsonl) summaries. Summary validation accepts a faithful record of loss. It checks counts and selected clock evidence. Full per-exchange validation requires the raw capture.

```sh
source env.sh
pkg=tests.server.admission.receive_stamps
dir=tests/server/admission/receive_stamps
lean "$dir/Receive.lean"
python -m "$pkg.control" --replay "$dir/controls.json"
python -m "$pkg.summary"
python tools/netns.py python -m unittest "$pkg.test_stamps" "$pkg.test_report"
python tools/netns.py python -m "$pkg.control"
```

Choose two available CPUs and an unused output directory for each capture. If namespaces are unavailable, coordinate exclusive use of the example port 18096 and omit the launcher. The raw client records remain under the chosen directory. Capture and raw replay exit nonzero on loss or incomplete observations. All three recorded captures and their raw replays returned 1.

```sh
dotnet build examples/csharp -c Release
work=$(mktemp -d)
python tools/netns.py python -m "$pkg.run" --keep "$work/pairs" --cpus 2 4
python -m "$pkg.run" --replay "$work/pairs" > "$work/summary.jsonl"
```

## Independent replay

At 157c491 reviewer `measure` reproduced the two raw replays byte for byte in a detached checkout. The reviewer found that a waiter's send completion could follow receipt and that selected records could contradict the saved counts. We now bound the waiter's receipt from connection completion, the last available observation before its send. We also check selected samples against their clock brackets and gap counts, verify the failed peer and require the failed observation to follow the attempt. Both raw replays still produce the same summaries. The [tests](test_report.py) include the fast waiter and deliberate changes to counts, failure time, peer identity and clock bracket.


At 30465b1 reviewer `err_exchange` found that a summary could put the worst verified delay on the same request a peer lost. It could also report a smaller maximum than another saved interval. The [summary checks](summary.py) now verify the peer and port mapping, the last possible verified request per peer, the maximum delay, clock overlap and sleep bounds. They retain the distinction between immediate first follow-ups and later attempts with a requested sleep. The plain driver also checks loss order and timing.

At c278064 the same reviewer replayed all three summaries and seven report tests in a fresh archive. Of 20 inconsistent edits one still passed. A five-second waiter could fit into a shorter launch according to the checker. Both readers now bound the rounded duration by the server meter window. The tests include that edit and a negative duration.
