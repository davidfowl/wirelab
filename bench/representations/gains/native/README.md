# What does the contiguous reader cost under native Rattle?

[Issue #316](https://github.com/davidfowl/wirelab/issues/316) isolates the
reader already on main. [The baseline](https://github.com/davidfowl/wirelab/commit/fc62fa15)
and [candidate](https://github.com/davidfowl/wirelab/commit/3df935bb) include
the same listener change. Only message.rs differs in the Rattle library.
The application, endpoint policy and response writer stay the same.

**Decision** — Keep the shipped reader for its storage behavior. The
results do not establish a general CPU or latency improvement. The original
reader copied a whole line before deciding which values needed an owner.
The new reader can visit a complete line in place. A selected value still
has to survive the next read. The [native capacity study](../../native/)
on earlier sources measured 4,103 B → 0 B of scratch for an ignored 4 KiB
value on contiguous input. With one byte per read both designs needed
8,192 B. Long names can need additional space. There is no new API or
change to the limits.

## What repeated?

Both revisions passed the public server suites and all seven ordinary
binary-to-verdict comparisons each. The native harnesses matched their
verdicts, with 20 tests passing before and 22 after. Each timing build
also passed the endpoint checks and the five-request pipeline check.
The [original capture](driver.txt) and [repeat](repeat/driver.txt) used
the same two optimized executables. Each covered 288 rows and 1,425,408
timed exchanges, including the identical-build controls. Every recorded
reply signature matched its fixture.

* A selected 4 KiB field used 5.1% and 2.2% less CPU in the longer
  separate-core comparisons. Its shared-core changes were −2.3% and
  −8.1%. Only the second exceeded the corresponding identical-build gap.
* A selected 16 B field cost 6.6% and 12.0% more CPU on a shared core.
  On separate cores the longer runs disagreed. Mixed CPU went from
  −9.3% to +0.1% in those runs. Pipeline CPU and p99 both reversed.
  Recheck short selected values on a quiet host before extending this
  design. The next comparison should separate name normalization from
  visiting the input.
* End RSS and private dirty memory include storage from earlier cases on
  the same listener. The long runs changed median RSS by at most 6 KiB.
  These samples cannot establish bytes allocated per message. The
  [allocator results](../) use rustc. The native timing builds have no
  allocator meter.

### Two runs with 8,192 exchanges per sample

Each cell gives [first](current.csv) / [repeat](repeat/current.csv).
Arrows connect the two medians, original → shipped. Parentheses show
the median percentage change within six pairs. Its sign can differ
from the ratio of the medians. CPU is server process time per exchange.

| Case | CPU µs (paired change) | RSS KiB | Private dirty KiB | p99 µs |
|---|---:|---:|---:|---:|
| small | 69.0 → 67.5 (−1.7%) / 67.3 → 67.1 (−2.7%) | 1140 → 1142 / 1146 → 1146 | 428 → 424 / 430 → 426 | 1669 → 1634 / 1678 → 1615 |
| wide | 274.6 → 273.7 (+2.5%) / 296.6 → 277.4 (−6.3%) | 1136 → 1138 / 1146 → 1146 | 424 → 420 / 430 → 426 | 2528 → 2521 / 2563 → 2526 |
| one | 79.2 → 72.5 (+3.4%) / 79.7 → 76.8 (−1.8%) | 1136 → 1136 / 1146 → 1140 | 420 → 416 / 430 → 422 | 1800 → 1719 / 1771 → 1771 |
| large | 270.0 → 259.6 (−5.1%) / 285.6 → 286.3 (−2.2%) | 1136 → 1136 / 1146 → 1140 | 420 → 416 / 430 → 422 | 2534 → 2498 / 2505 → 2523 |
| mixed | 87.8 → 82.9 (−9.3%) / 89.7 → 86.3 (+0.1%) | 1148 → 1144 / 1146 → 1146 | 432 → 426 / 430 → 428 | 2273 → 2229 / 2337 → 2289 |

### All eleven cases on separate cores

Median paired changes, [first](all.csv) / [repeat](repeat/all.csv).
Each sample covers 4,096 exchanges. A split send does not guarantee a
reader refill. The in-memory checks force refills.

| Case | CPU | RSS | Private dirty | p99 |
|---|---:|---:|---:|---:|
| small | −9.5% / −2.5% | −0.3% / +0.2% | −0.3% / +0.0% | −8.0% / −0.9% |
| wide | +0.3% / +0.8% | −0.3% / +0.2% | −0.3% / −0.4% | +2.2% / +1.1% |
| absent | −9.9% / −3.1% | −0.3% / +0.2% | +0.2% / −0.5% | −11.4% / −5.9% |
| one | −5.0% / −5.2% | −0.3% / +0.2% | +0.2% / −0.5% | −4.2% / −0.4% |
| large | −1.8% / 0.0% | −0.3% / +0.2% | +0.2% / −0.5% | −0.3% / +2.2% |
| fixed | −12.2% / +2.2% | +0.0% / +0.2% | +0.2% / −0.5% | −5.5% / +2.0% |
| many | −2.5% / +1.0% | −0.3% / −0.3% | +0.2% / −0.9% | +0.6% / −1.0% |
| echo | −11.8% / −0.4% | −0.3% / −0.3% | +0.2% / −0.9% | −4.6% / +2.1% |
| mixed | −5.8% / −1.8% | −0.3% / −0.3% | −0.2% / −0.9% | −1.4% / −0.1% |
| pipeline | −3.8% / +6.8% | −0.3% / −0.3% | −0.2% / −0.9% | +5.7% / −6.7% |
| split | −3.6% / −1.4% | −0.7% / +0.3% | −0.7% / +0.0% | −0.8% / +2.0% |

### Short alternating bursts on a shared core

For each [first](interleaved.csv) / [repeat](repeat/interleaved.csv)
comparison, parentheses give the median absolute gap between two copies
of the original executable in that run ([first](identical.csv),
[repeat](repeat/identical.csv)). This measures variation on the same
schedule. It is not a confidence interval.

| Case | CPU | RSS | Private dirty | p99 |
|---|---:|---:|---:|---:|
| small | −8.0% (9.2%) / +11.2% (7.4%) | −0.9% (1.8%) / −4.2% (4.0%) | −3.4% (4.1%) / −9.4% (9.2%) | −17.0% (21.0%) / +23.0% (17.5%) |
| one | +6.6% (8.2%) / +12.0% (7.4%) | −0.3% (2.3%) / −1.1% (3.0%) | −3.0% (5.5%) / −2.8% (6.8%) | −15.9% (20.3%) / +1.7% (11.0%) |
| large | −2.3% (5.0%) / −8.1% (3.3%) | −1.3% (0.7%) / −0.9% (1.0%) | −4.2% (1.2%) / −2.5% (1.2%) | +3.0% (14.1%) / −13.7% (11.0%) |
| mixed | +1.4% (18.7%) / −5.4% (4.8%) | −1.1% (2.3%) / −4.3% (4.9%) | −3.4% (5.8%) / −9.6% (11.1%) | −0.1% (24.5%) / +1.7% (15.8%) |

## Verification and timing

[The driver](run.sh) checks both revisions and the pinned compiler digest.
It builds the ordinary library and consumers with contracts, compares all
seven binaries with their verdicts and runs the public ownership, framing,
admission and boundary tests. [The in-memory test runner](representations.py)
adds a native test target after those checks. Each revision has a disposable
source tree and Bazel output directory. The test build can reuse unchanged
actions from its own server build. The directory goes away before the next
revision so two full proof builds never need to fit on disk at once.
The test runner uses each
revision's own representation checks. In both disposable test copies, the
pipeline callback takes the response body with `std::mem::take`. Moving
one field directly out of a struct with private fields conflicts with
[the pinned compiler's ownership rule](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/cli/src/messages/compile.rt#L358-L359).
The library, assertions and timing consumer remain unchanged.

The in-memory tests matter because two socket sends
can coalesce. The candidate tests also force field refills and check the
line limit on an ignored field.

Only after these checks does the driver build the separate optimized
timing consumers. Those executables have no verifier verdict. Both must
pass the shared route and field checks. The four captures use six pairs,
alternating the order of the builds and rotating the first workload.

| Capture | What each build runs per pair | CPU placement |
|---|---|---|
| all.csv | 4,096 exchanges on each of 11 workloads including split sends, 16-request pipelines and two concurrent clients | Separate client and server |
| current.csv | 8,192 each for small GET, ignored 4 KiB field, short or large selected field and mixed traffic | Separate client and server |
| identical.csv | Two processes running the original binary, 4,096 each on small GET, short or large selected field and mixed traffic | Shared core |
| interleaved.csv | Same short bursts as identical.csv, with one process per revision | Shared core |

The driver records the driver and source revisions, arguments and timing
binary digests in `driver.txt`. It hashes each CSV as the run finishes.
The [report](report.py) checks `captures.sha256` to catch accidental swaps
between the two control files, which have the same schedule. It also checks
the exact schedule, reply signatures,
request counts, positive finite measurements and percentile order.
It compares the reply signatures with the published fixtures. All
performance ratios use only native results. For the interleaved run,
compare the median within-pair change with the median absolute change
between identical processes. These gaps describe noise on this host.

## Reproduce

To replay both archived runs without building a server, run from the
repository root.

```sh
m=bench.representations.gains.native
python -B -m "$m.report"
python -B -m "$m.report" bench/representations/gains/native/repeat
```

For a fresh capture start at the checkout containing this directory with the pinned toolchains
installed. The two source trees must be clean siblings of this checkout.
Run one comparison at a time with exclusive access to the Bazel paths
cache and loopback ports. Use tools/netns.py if supported. Pick two
available CPUs and supply a fresh output path. To repeat timing only,
reuse the same before/native and after/native executables in a new
directory and repeat the four capture calls in run.sh from the candidate
checkout. Check that the driver records match before comparing the runs.

```sh
source env.sh
m=bench.representations.gains.native
python -B -m unittest "$m.test_report" "$m.test_representations"
git worktree add --detach ../gains-before fc62fa15
git worktree add --detach ../gains-after 3df935bb
out=$(mktemp -d)
SERVER_CPU=4 CLIENT_CPU=3 bash bench/representations/gains/native/run.sh \
    ../gains-before ../gains-after "$out/captures"
python -B -m "$m.report" "$out/captures"
```
