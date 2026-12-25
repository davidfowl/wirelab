[.NET benchmarks](../dotnet) / [#163](https://github.com/davidfowl/http11/issues/163)

# What does it cost to write an error through a string?

**504 to 592 extra managed bytes per failed exchange** in both BenchmarkDotNet comparisons. The ordinary 200 response already uses the byte writer. The private change leaves that path alone.

The public server builds error replies by [formatting a status line and Date](../../src/csharp/Server.cs) into text, concatenating fields, then [encoding the result](../../src/csharp/Wire.cs) into a rented byte array. The three StringBuilder sites under src/csharp belong to command-line and test programs excluded from [the library](../../src/csharp/Http11/Http11.csproj).

The [disposable replacement](ErrorWriter.cs.in) formats directly into the existing per-connection buffer using spans, UTF-8 literals and Utf8Formatter. It requests 128 bytes for short responses or 256 for the longer GET response when no buffer exists, instead of starting with an entire 8 KiB line. The connection retains the lease through the awaited transport write. No unsafe blocks. [Only three call sites change](variant.py) in a temporary copy.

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

The driver also suspends each final write, checks that the caller is waiting and compares every byte again before releasing the transport's reference. At b4cb090, err_exchange independently reproduced all seven inline and delayed cases on both builds. In three separate builds, **removing Reset** leaked staged bytes into the 500, **omitting the HEAD guard** sent unwanted content and **returning the buffer early** changed bytes during a pending write. All three controls failed for the expected reason.

## Where does the proof stop?

The [stock reader](../../verification/eof_path.py) and [Lean decoder](../../lean/EOFIL.lean) bind the outer error handler to a sequence that includes Start, Concat and Write. With the private DLL, the old reader looks for Start at IL_11b4. That location is inside the operand of WriteError at IL_11b3. The [check](check_eof.py) identifies this precise failure **before Lean runs**. A successful byte comparison cannot restore this connection.

The [private proof experiment](proof) now binds WriteError to the status, close flag, field block and awaited output on both Release assemblies. It reuses the updated [head EOF checks](../../evidence/check-head-eof.py) from [#164](https://github.com/davidfowl/http11/issues/164). Before shipping, integrate that evidence with the release checks, update the string-specific altered reply in [framing edges](../../evidence/check-framing-edges.py) and investigate the throwing-handler CPU result below. The private decoder leaves runtime, buffer and transport assumptions explicit.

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

**Handler failure remains a possible regression.** No row reached the [earlier investigation threshold](../dotnet/field-names) of seven slower pairs with both median increases above 5%. A short tiered sample includes JIT work. Process CPU covers all threads. The separate allocation counter covers only the synchronous driver thread. With tiering disabled, its medians agree with BenchmarkDotNet to the nearest byte. With tiering enabled some stock medians were higher. The median process peak working set across all cases was 62.91 → 62.95 MiB with tiering and 69.96 → 69.69 MiB without it. This includes startup and runtime costs. It cannot isolate the rented buffer.

These experiments cover failed and successful one-request connections, including handler exceptions and validation costs. They do not measure persistent traffic, socket throughput or tail latency. The host was shared. Concurrent compilation ran on other logical CPUs during part of the repeat.

## Reproduce

From the repository root on Linux with an available CPU. Source at 709e2c2, driver at b4cb090, repeat runner at 4c2d037. The two captures rebuilt separately. The [first hashes](results/builds.json) and [repeat hashes](results/cpu/builds.json) identify matching drivers within each comparison. SDK 11.0.101, runtime 11.0.1, Lean 4.19.0, AMD EPYC 9V74.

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
python "$folder/run.py" --controls --proof
```

The final command expects the old reader to reject the private library at the changed call. Update the control once the reader supports the new writer.
