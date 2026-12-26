[Native Rattle](../README.md) / Response fields

# How much does scanning a response field cost?

**Keep the scalar writer.** The [experimental implementation](https://github.com/davidfowl/wirelab/blob/175bd22c63be4ff50d7bed074c620be7ba90fbd1/src/rattle/src/lib.rs#L406-L433) consistently helped very wide response fields. It also cost time on short values, even though those still used the scalar rule. The [quieter repeat](quiet4096/fields.csv) ruled out adopting this change on the evidence available. The code stays on the experiment branch.

The [baseline writer](https://github.com/davidfowl/wirelab/blob/fec3aebe3c2d8d1b248422d3e948253661d334c2/src/rattle/src/lib.rs#L406-L417) accepts HTAB and printable ASCII in response values. That is the project's narrower profile of [RFC 9110 §5.5](https://www.rfc-editor.org/rfc/rfc9110#section-5.5). In the candidate a vector block is valid exactly when each of its 16 lanes is 9 or in 32–126. Full blocks are disjoint. The scalar rule still covers the tail, every value shorter than 4,096 bytes and the compatibility build.

## Which values got faster?

In the [first comparison with the 4,096-byte cutoff](threshold4096/fields.csv) every timed batch at 4,096, 4,097 and 8,189 bytes finished sooner with the block scan. Below 4,096 bytes the combined time fell in 6 of 12 pairs. **The clear gain is confined to wide values.** The table shows medians of batch means in ns per exchange. Negative paired changes favor the new build. A median difference can disagree with the difference of medians.

| Value bytes | Scalar | Block build | Paired change | Paired range | Faster |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 3,098 | 3,970 | +427 | −2,363 to +5,529 | 4/12 |
| 25 | 3,203 | 3,929 | +515 | −2,080 to +2,897 | 5/12 |
| 128 | 3,741 | 3,312 | −67 | −23,950 to +3,346 | 7/12 |
| 1,024 | 4,825 | 4,603 | −65 | −20,226 to +2,351 | 6/12 |
| 2,048 | 5,679 | 6,326 | +176 | −25,312 to +14,469 | 6/12 |
| 4,095 | 7,190 | 7,889 | +568 | −57,485 to +23,759 | 4/12 |
| 4,096 | 7,851 | 4,823 | −3,909 | −7,119 to −590 | 12/12 |
| 4,097 | 8,265 | 4,438 | −3,361 | −12,460 to −455 | 12/12 |
| 8,189 | 13,179 | 5,900 | −7,484 | −22,559 to −4,384 | 12/12 |

We alternated which build ran first on CPU 1 of an AMD EPYC 9V74 Linux host with a four-CPU quota. Each of 24 processes took the same 15 widths in ascending order, 256 warmups then 16,384 measured exchanges per width. Across all widths, median throughput rose from 181,332 to 212,711 exchanges/s. [Process CPU](threshold4096/process.csv) including startup and warmups fell from 1,363 to 1,121 ms, lower in 10/12 pairs. A fifth of the workload used values of at least 4,096 bytes. These rates do not predict live workloads or tail latency.

The eight widths under 128 bytes together took 10.85 ms longer at the median paired difference, about 83 ns per exchange. Five pairs improved and seven regressed. The 8-byte paired differences alone ranged from −29,899 to +11,243 ns per exchange. The short path still incurs a threshold branch. This run cannot establish equal performance on common small fields.

In the two published images, disassembly of `Response::append_field` shows the same four vector append calls. In the new image a compare against `0x1000` skips directly to scalar handling for small values. The new block loop contains byte comparisons and no calls. It borrows the input slice without allocating a second buffer. The identical 14,336 KiB median Linux `wait4` high-water readings include the launcher and cannot resolve native memory use. We did not count allocations across the full request.

## Why the repeat changed the decision

The [repeat](quiet4096/fields.csv) used the same executable hashes, CPU, order and counts while the other compiler and benchmark jobs were paused. For the eight widths under 128, the block build took 72.04 ms longer per pair at the median, about 550 ns per exchange. It improved in only 4 of 12 pairs. At 25 bytes the scalar build took 2,742 ns per exchange and the candidate took 3,466. The large values still improved in 10/12 pairs at 4,096, 11/12 at 4,097 and 12/12 at 8,189.

| Widths | Scalar exchanges/s | Candidate exchanges/s | Faster pairs |
| --- | ---: | ---: | ---: |
| Under 128 bytes | 306,227 | 267,734 | 4/12 |
| All under 4,096 bytes | 247,688 | 207,529 | 4/12 |
| 4,096 bytes and up | 113,057 | 185,673 | 11/12 |
| All 15 widths | 201,446 | 192,643 | 8/12 |

Each rate is the median of per-process exchange count divided by the sum of the selected elapsed times. Paired wins compare elapsed times within the same pair. [CPU](quiet4096/process.csv) fell in eight pairs, yet the medians across processes rose from 1,222 to 1,275 ms. This spread and the repeated small-field cost make the result unsuitable for a general-purpose server. The measurements do not isolate a cause for the small-field difference. [Hyperfine](hyperfine/README.md) measured complete processes separately. The candidate had lower median wall time in both orders (1.519 → 1.204 s and 1.561 → 1.514 s). Each process includes all three wide cases. A combined win there cannot answer whether ordinary short fields got faster.

## The exchange

[writer.rs](writer.rs) sends one closing GET through `ServerProtocol::serve_transport` into a real handler with one owned `X` header and an empty body. It checks the status and every response byte except the 29 changing Date bytes. The transport lives in memory. These elapsed times include parsing, handler allocations, serialization and output checks. They exclude sockets, scheduling an idle connection and network backpressure.

Before timing each build, [run.py](run.py) checks its published bytes against its native verdict. Then it requires 1,415,270 exchanges. At every length 0–65 and 127–145 we check an all-`x` value, then independently replace each position with all 256 byte values. For each length 4,095–4,111, we check the all-`x` case and vary the first 16 and last 31 positions the same way. That covers every lane of both the first and last complete block and every tail byte. The scalar oracle predicts HTTP 200 with exact field bytes or the existing 500 response. Both native builds and the scalar compatibility run passed all 1,415,270 cases each. A deliberately mismatched program and verdict stopped the driver before launch. It tests one varied byte per input. Rattle's existing proof obligations remain in force. The verdict alone does not establish equivalence for arbitrary field values.

## What does the proof cover?

Run `lean lean/ResponseFieldScan.lean`. In [the independent list model](../../../lean/ResponseFieldScan.lean), `ResponseFieldScan.partition` proves that taking 16 bytes at a time and then scanning the scalar tail covers the whole list. `exact` proves that for **every cutoff and byte list**, acceptance is equivalent to every byte being 9 or in 32–126. Both checks depend on `propext` and `Quot.sound`, as do the following controls.

`interior` rejects 127 between any prefix and suffix. `skippedBlock` tests the block algorithm directly on 48 bytes. A loop that checks 16 and advances 32 misses the only 127 at offset 16 and accepts the value. The correct loop rejects it. The production threshold would use scalar code at that length, which is why [the separate native controls](chunks.rs) also check interior bytes on the wide path.

Lean models the lane comparisons and partition rule. The correspondence to Rattle's `as_chunks`, the generated instructions, the CPU and the rest of the writer remains outside that theorem.

## Why keep scalar for short values?

The first version switched at 16 bytes. It used a separate early return for the tail and omitted the inline hint. At 4,096 bytes it was faster in [7/8 pairs](pairs/fields.csv) and [12/12 on repeat](repeat/fields.csv). At 25 bytes it won only 5/8 and then 3/12. The repeat went from 3,558 to 4,053 ns per exchange at that width. These were shared-host runs, each on CPU 3. The first run used 8,192 exchanges per size and process, and the repeat used 16,384. The [initial](pairs/process.csv) and [repeat](repeat/process.csv) process records include all SHA-256s. Those builds checked the original 0–65 range (549,186 exchanges each).

The [second version](threshold128/fields.csv) inlined the scan, shared its scalar tail and switched at 128. Its [two native programs](threshold128/process.csv) and the scalar compatibility build passed all 1,210,709 cases at 0–65 and 127–145. In twelve pairs of 16,384 exchanges per size on CPU 1, the new version won only 4/12 at 128 bytes and 6/12 at 1,024. It won 12/12 at 4,096 and 8,189. The host was busy and the paired changes at 128 ranged from −5,810 to +6,173 ns. We kept the scalar scan below 4,096 bytes, the first size with consistent gains. These runs do not identify the optimal threshold.

## Reproduce on Linux

Use the [pinned toolchain](../../../src/rattle/README.md). Fetch the `http11-rattle-field-scan` branch if the experiment commit is missing. From this revision's repository root, stage two isolated copies at the same depth as `src/rattle` so their relative toolchain paths resolve. Replace the example in each scratch tree with the same benchmark. No example or server sources in the checkout are edited.

```sh
source env.sh
mkdir -p ../scratch
work=$(mktemp -d ../scratch/fields.XXXXXXXX)
for side in before after; do
    rev=fec3aeb
    if [ "$side" = after ]; then rev=175bd22; fi
    mkdir "$work/$side"
    git archive "$rev" src/rattle | tar -x --strip-components=2 -C "$work/$side"
    cp bench/rattle/fields/writer.rs "$work/$side/examples/hello.rs"
    (cd "$work/$side" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :hello)
done
taskset -c 1 python bench/rattle/fields/run.py "$work/before/bazel-bin/hello" \
    "$work/after/bazel-bin/hello" "$work/results" --pairs 12 --count 16384
```

To test interior positions separately, use [chunks.rs](chunks.rs) as the entry point in a third copy. It places HTAB and DEL eight bytes into each block at 4,096 and 8,189 bytes, including the final partial block. Then it tries an otherwise printable 8,190-byte value. Together with the three bytes in `X: `, that makes 8,193 bytes, one over the field cap. All 1,536 marker checks and the over-limit 500 passed on the separate native image (SHA-256 `a9a4ce56d47d1a79ee89e0929e33355d12c55d8ea85a0e50057edc203dd0c906`). Neither measured program includes this extra control.

```sh
mkdir "$work/markers"
git archive 175bd22 src/rattle | tar -x --strip-components=2 -C "$work/markers"
{
    sed -e '/^fn main()/,$d' -e 's/{Duration, Instant}/Duration/' bench/rattle/fields/writer.rs
    cat bench/rattle/fields/chunks.rs
} > "$work/markers/examples/hello.rs"
(cd "$work/markers" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :hello)
cmp "$work/markers/bazel-bin/hello" "$work/markers/bazel-bin/hello.verdict"
"$work/markers/bazel-bin/hello"
```

The baseline and candidate use the same Rattle sources except for the field scan. A stale scratch overlay failed the source check before candidate compilation. We rebuilt with the original archive, checked both source snapshots and used only verified images for timing. The recorded runs replayed the audited Bazel actions, reusing unchanged dependencies and the unchanged baseline library. The changed library went through Interface, Bodies, Contracts, Theorem and Typing. Both benchmark programs went through Bodies, Theorem, Verdict and Publish with compiler SHA-256 `f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0`. The native target already [assumes x86-64-v3](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/THREAT_MODEL.md). The new code uses only safe slice and portable SIMD operations. A rustc compatibility run exercises only the scalar implementation.

To exercise the scalar fallback against the same expected responses, use the following in the same shell. This separate check does not produce a native verdict.

```sh
rustc --edition=2024 -O -A dead_code --crate-name http11 --crate-type rlib \
    src/rattle/src/lib.rs -o "$work/libhttp11.rlib"
rustc --edition=2024 -O --extern http11="$work/libhttp11.rlib" \
    bench/rattle/fields/writer.rs -o "$work/compat"
"$work/compat" 0
```
