[Native writer experiments](../README.md) / Hyperfine

# Does the field scan change the cost of a complete run?

[Hyperfine 2.0.0](https://github.com/sharkdp/hyperfine/releases/tag/v2.0.0)
launches the two native Rattle programs directly. Each process exercises
all [15 widths](../writer.rs) in ascending order. The elapsed and CPU
times cover startup, 256 internal warmup exchanges and 16,384 further
exchanges at **each** width, response checks, printing and exit. That is
249,600 exchanges per process. Only three widths use the new vector path.
This mix gives each width the same weight. Real traffic may have a
different distribution.

For each command Hyperfine discards one whole warmup process and records
five fresh processes. The first block runs the scalar program followed by
the new program. The second block reverses the order. All measurements in
one command finish before the next command starts. Compare the two blocks
separately to see whether order matters. Use the [paired measurements](../README.md)
to examine individual widths.

## Results on 2026-12-25

The [raw results](whole.json) cover 20 measured processes on CPU 1 with
no additional CPU quota throttling. Both rows show the scalar build
(`df42ae0`) first in each comparison, regardless of launch order. Each
cell is a median across five processes. The percentage compares medians
within a block.

| Launch order | Elapsed seconds, scalar → candidate | Change | CPU seconds, scalar → candidate | Change |
|---|---:|---:|---:|---:|
| Scalar first | 1.519 → 1.204 | −20.7% | 1.513 → 1.199 | −20.8% |
| Candidate first | 1.561 → 1.514 | −3.1% | 1.516 → 1.436 | −5.3% |

The candidate (`aab48de`) finished sooner at the median in both blocks.
The size of the gain varied widely. Two blocks cannot distinguish an
order effect from background load. All processes reported the same peak
RSS of 1,476 KiB, which may include the launcher's memory before exec.

**Keep the scalar writer.** A win across this mix can hide slower common
operations. The [per-width repeat](../quiet4096/fields.csv) found a
regression on short fields. The aggregate result gives no guarantee for
an application that rarely writes a 4,096-byte field.

## Reproduce on x86-64 Linux

Follow the [native build instructions](../README.md#reproduce-on-linux)
through the build loop to set up `$work`. Then run the following from the
repository root. Choose a permitted CPU. The archive goes into the same
temporary workspace as the builds.

```sh
set -eu
package=hyperfine-v2.0.0-x86_64-unknown-linux-musl
curl -fsSL "https://github.com/sharkdp/hyperfine/releases/download/v2.0.0/$package.tar.gz" \
    -o "$work/hyperfine.tar.gz"
echo "38e59087bd65520930a13cf513d8a493b7043741e8ad62349a8a9929eb61bc5c  $work/hyperfine.tar.gz" | sha256sum -c -
tar -xzf "$work/hyperfine.tar.gz" -C "$work" --strip-components=1 "$package/hyperfine"
taskset -c 1 python bench/rattle/fields/hyperfine.py "$work/hyperfine" \
    "$work/before/bazel-bin/hello" "$work/after/bazel-bin/hello" "$work/whole.json"
```

The [runner](../hyperfine.py) checks the extracted tool's SHA-256, checks
both programs byte for byte against their native verdicts and requires
distinct builds. In a private temporary directory it runs each program
with count zero and requires the exact success line for 1,415,270 response
checks. It then checks a one-exchange sample at each width against the
expected CSV, allowing only elapsed times to vary. The writer checks
response bytes during every timed run, except for the changing Date value.

The output combines both Hyperfine JSON exports with the program hashes,
CPU affinity, run counts and widths. Each recorded process must exit
successfully. The runner checks command order, sample counts, units and
medians against the individual measurements. Peak resident memory is a
process high-water mark. It cannot tell us allocation counts or retained
bytes in the server. No sockets, connection scheduling or network
backpressure are involved.
