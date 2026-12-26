[.NET benchmarks](../dotnet) / [#163](https://github.com/davidfowl/wirelab/issues/163)

# What does it cost to write an error through a string?

**504 to 592 extra managed bytes per failed exchange** in both BenchmarkDotNet comparisons. The ordinary 200 response already uses the byte writer. That path stays unchanged.

The [server writer](../../src/csharp/ResponseBuffer.cs) formats directly into the existing connection buffer using spans, UTF-8 literals and Utf8Formatter. It requests 128 bytes for short responses or 256 for the longer GET response when no buffer exists. The connection retains the lease through the awaited transport write. No unsafe blocks. The three StringBuilder sites under src/csharp belong to command-line and test programs excluded from [the library](../../src/csharp/Http11/Http11.csproj).

In [#176](https://github.com/davidfowl/wirelab/issues/176) we promoted the measured writer. The tables below preserve the original labels. **Stock** means the former string implementation. **Private** or **utf8** means the byte writer tested before promotion. The [comparison driver](variant.py) now builds the checked-in sources for utf8 and restores only the three old calls in a temporary stock build. The new helper methods remain present but unused by those calls. The historical build hashes belong to the original captures.

## What did we check?

Each [exchange](Exchange.cs) invokes the public ServeConnectionAsync on an in-memory transport. One new connection serves one request. The runner checks the status, parses exactly 29 bytes for the Date, compares all remaining bytes, and verifies dispatch, flush, continuation and write counts. The 505 replies preserve the current HTTP/1.1 response to a version the library does not serve.

| Scenario | What reaches the client | Stock B | Private B | Saved B |
|---|---|---:|---:|---:|
| Ordinary success | 200 with no content | 912 | 912 | 0 |
| Handler throws | 500 | 1,712 | 1,208 | 504 |
| Continuation throws after a flushed 103 | One 103 followed by one 500 | 1,712 | 1,208 | 504 |
| Generated body throws with 200 already staged | Only 500 | 1,880 | 1,376 | 504 |
| Missing Host | 400 without dispatch | 1,256 | 752 | 504 |
| Unsupported version on GET | 505 with 18 bytes | 1,120 | 528 | 592 |
| Unsupported version on HEAD | 505 with length 18 and no body | 1,088 | 528 | 560 |

The driver also suspends each final write, checks that the caller is waiting and compares every byte again before releasing the transport's reference. At 6b9cb95, err_exchange independently reproduced all seven inline and delayed cases on both builds. In three separate builds, **removing Reset** leaked staged bytes into the 500, **omitting the HEAD guard** sent unwanted content and **returning the buffer early** changed bytes during a pending write. All three controls failed for the expected reason.

The [regular transport check](transport/Program.cs) runs without BenchmarkDotNet. For each of the seven rows it also delays an I/O failure and cancels a pending write. Cancellation must reach the transport while the server is still waiting. The stream checks the bytes again before completing with the injected error or cancellation. The caller must observe the failure. The test checks these schedules and does not prove pool ownership for every interleaving.

One [historical mutation](https://github.com/davidfowl/wirelab/blob/817c5c151105d0c7b69832fb8fc608558b0a1f0b/evidence/mutation/server-socket-free.csv#L196) increased the 505 length from 18 to 19. It survived the original [socket-free suite](../../evidence/MUTATION.md). Repeating it in the [current writer](../../src/csharp/ResponseBuffer.cs) failed the GET comparison. Omitting the HEAD guard failed the HEAD comparison. The [control runner](run.py) checks the scenario as well as the error. This replays one survivor and leaves the original sweep intact.

## Where does the proof stop?

The [original reader](https://github.com/davidfowl/wirelab/blob/2ef0b2e/verification/eof_path.py) looked for Start at IL_11b4, inside the operand of WriteError at IL_11b3 in the [private experiment](https://github.com/davidfowl/wirelab/tree/84a3beb/bench/dotnet-error-writes/proof). Byte comparisons passed even though that connection to the proof was lost.

The [release check](../../verification/error_writer) now binds the status, close flag, field bytes and awaited output in both Release assemblies. The [comparison](check_eof.py) checks that the historical string path fails the new reader. GET and HEAD 505 and application failures rely on the transport tests for their call sites.

## Measurements

BenchmarkDotNet 0.16.0-preview.2 ran three warmups and five 150 ms target iterations per case in process. We used the same application binary with two different libraries, in [stock](results/1-stock.json), [private](results/2-utf8.json), [private](results/3-utf8.json), [stock](results/4-stock.json) order. Both pairs reported identical managed allocation counts within each policy. The report uses all five raw workload times, including outliers that BenchmarkDotNet may exclude from its summary. Even the unchanged success control varied from 2.16 to 6.28 µs. Short-run elapsed times alone cannot establish a speedup.

The [repeat](results/cpu/repeat.jsonl) used a fresh process per arm with eight pairs per tiering mode. Each process runs all seven scenarios in a fixed order with 4,096 warmups and 16,384 measured connections per scenario. Each row below reports the median paired change (private relative to stock). A positive value means more time. Counts are pairs slower on both CPU and elapsed time.

| Scenario | Tiered CPU | Elapsed | Slower / 8 | Tiering off CPU | Elapsed | Slower / 8 |
|---|---:|---:|---:|---:|---:|---:|
| Success | +20.0% | +21.5% | 5 | −2.7% | −3.1% | 3 |
| Handler | +38.3% | +45.0% | 6 | +1.7% | −4.0% | 3 |
| Hints | −5.4% | −7.6% | 3 | +8.0% | +6.9% | 4 |
| Staged | −8.1% | −0.8% | 4 | −11.8% | −10.0% | 2 |
| Rejection | −6.3% | −10.8% | 3 | −17.4% | −22.3% | 2 |
| GET 505 | −35.7% | −34.6% | 2 | −38.3% | −38.3% | 2 |
| HEAD 505 | −23.9% | −25.1% | 1 | −33.7% | −33.7% | 2 |

**The original handler result did not repeat in [#170](handler).** The later measurement found three of eight tiered pairs slower on both metrics. Repeating the stock binary changed the timing comparison. We have no speed ranking. No row reached the [earlier investigation threshold](../dotnet/field-names) of seven slower pairs with both median increases above 5%. A short tiered sample includes JIT work. Process CPU covers all threads. The separate allocation counter covers only the synchronous driver thread. With tiering disabled, its medians agree with BenchmarkDotNet to the nearest byte. With tiering enabled some stock medians were higher. The median process peak working set across all cases was 62.91 → 62.95 MiB with tiering and 69.96 → 69.69 MiB without it. This includes startup and runtime costs. It cannot isolate the rented buffer.

These experiments cover failed and successful one-request connections, including handler exceptions and validation costs. They do not measure persistent traffic, socket throughput or tail latency. The host was shared. Concurrent compilation ran on other logical CPUs during part of the repeat.

## Did the savings survive promotion?

[Both pairs at 5b209ab](results/release) reproduced **every allocation count in the first table**. The [driver hash](results/release/builds.json) is identical across the two arms. We captured the runs before adding the cancellation and failure checks at 916ef4c. The server sources stayed the same. The default report verifies all 28 allocation counts against the historical capture and prints each process sample separately.

| Raw median in µs per exchange | Stock 1 | UTF-8 2 | UTF-8 3 | Stock 4 |
|---|---:|---:|---:|---:|
| Unchanged 200 | 6.706 | 3.618 | 20.916 | 14.794 |
| Throwing handler | 28.304 | 13.525 | 18.170 | 8.207 |
| Rejection | 11.211 | 46.902 | 22.822 | 21.536 |

Rejection took longer in both short comparisons. In the separate process samples, CPU for rejection went from 15.548 to 20.935 µs in the first pair and from 52.134 to 31.827 µs in the second. The unchanged 200 also varied by almost sixfold in elapsed time. Peak working sets spanned 65.35 to 66.78 MiB. These launches shared a host with compilation and proof checks. Two pairs cannot meet the eight-pair investigation protocol or settle [#5](https://github.com/davidfowl/wirelab/issues/5).

### Did the rejection slowdown repeat?

The [32 fresh processes](results/release/cpu/repeat.jsonl) at [8d96bc6](https://github.com/davidfowl/wirelab/commit/8d96bc6) used the same eight-pair schedule per tier setting as the original repeat. We rebuilt the driver after adding the failure checks, so use [these hashes](results/release/cpu/builds.json) for the repeat. Each cell gives median paired CPU change, median paired elapsed change and pairs slower on both measures. Positive means slower with the shipping writer.

| Exchange | Tiered CPU / elapsed / count | Tiering off CPU / elapsed / count |
|---|---:|---:|
| Success | +11.9% / +36.3% / 5 | +91.3% / +71.0% / 5 |
| Handler | −14.6% / +11.3% / 4 | +3.5% / −21.1% / 3 |
| Hints | −11.3% / +5.5% / 3 | −4.3% / −1.4% / 3 |
| Staged | −6.0% / −10.4% / 3 | −45.6% / −49.8% / 1 |
| Rejection | −39.6% / −31.8% / 0 | +3.5% / −17.4% / 3 |
| GET 505 | −44.6% / −30.8% / 0 | −39.0% / −33.1% / 2 |
| HEAD 505 | −61.2% / −64.3% / 3 | −35.9% / −53.7% / 1 |

No row crossed the seven-of-eight threshold. The unchanged success path had the largest apparent slowdown. That makes this a poor basis for estimating small differences or ruling out a regression. Median peak MiB went from 65.11 to 64.40 with tiering and from 70.04 to 69.78 without. With tiering off all seven allocation medians agreed with BenchmarkDotNet. Keep the [short comparisons](results/release) alongside these results.

Reviewer `observer_review` independently recomputed the 28 allocation counts, 14 paired comparisons, working sets and short medians from the raw files and confirmed both schedules.

## Reproduce

From the repository root on Linux with an available CPU. Source at 3b15d60, driver at 6b9cb95, repeat runner at 0de0bf6. The two captures rebuilt separately. The [first hashes](results/builds.json) and [repeat hashes](results/cpu/builds.json) identify matching drivers within each comparison. SDK 11.0.101, runtime 11.0.1, Lean 4.19.0, AMD EPYC 9V74.

```sh
source env.sh
folder=bench/dotnet-error-writes
python "$folder/report.py"
work=$(mktemp -d)
export DOTNET_PROCESSOR_COUNT=2
ulimit -c 0
taskset -c 2 python "$folder/run.py" --out "$work/results"
taskset -c 2 python "$folder/run.py" --repeat "$work/results/cpu"
python "$folder/report.py" "$work/results"
dotnet run --project "$folder/transport" -c Release
python "$folder/run.py" --controls --proof
```

The final command checks the new call, requires rejection of the old string call and runs four transport controls. The [release proof](../../verification/error_writer) has five additional controls.
