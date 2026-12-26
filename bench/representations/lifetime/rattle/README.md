# Reuse the chunk-size buffer for trailers

[Research #304](https://github.com/davidfowl/wirelab/issues/304) ·
[Trial patch](trial.patch) · [Memory samples](memory.csv)

**Keep this experimental.** On the normal echo, moving the 8-byte buffer
replaced an allocation with a growth call and increased requested bytes by
five. The body reader released eight bytes of scratch before dispatch.
These measurements use rustc compatibility builds.

At [6e6864e](https://github.com/davidfowl/wirelab/tree/6e6864e), the chunk
reader keeps a line vector while the trailer parser creates another.
A validated zero chunk ends size parsing. The trial moves its vector
into the existing field parser, which clears it before reading. The
vector drops with that parser. Initial headers still start fresh.
Both the request reader and the shared message pump use this transfer.
The same code checks chunk syntax, budgets and trailers, including the
final blank line before reuse. Published fields still own their bytes.

## What stays live

Each row below covers one buffered collection of `abc` through an
8,192-byte reader. Calls show fresh allocations plus reallocations.
The two live capacities include the chunk and trailer line vectors
just before the trailer parser returns. After collection only the
chunk cursor can retain scratch.

| Case | Calls before → after | Requested B | Live scratch B at trailer end | Scratch B after collection |
|---|---|---|---|---|
| Fixed control | 1+0 → 1+0 | 8 → 8 | N/A | 0 → 0 |
| Empty trailer section | 2+0 → 2+0 | 16 → 16 | 8 → 8 | 8 → 0 |
| `X: y` | 6+0 → 5+0 | 218 → 210 | 16 → 8 | 8 → 0 |
| `X-Note: end` | 6+0 → 5+1 | 228 → 233 | 19 → 16 | 8 → 0 |
| 4 KiB X-Pad and X-Note | 8+0 → 7+1 | 8,421 → 8,421 | 4,111 → 4,103 | 8 → 0 |

The 11-byte echo trailer fits a new 11-byte vector. Growing an 8-byte
vector requests 16 bytes. With a one-byte reader both builds grow the
trailer vector incrementally. Transfer saves the first 8-byte allocation
on every nonempty case. The wide trailer still requires ten growth calls.

[The probe](probe.rs) uses the [compatibility allocator](../../rattle/alloc.rs)
around `RequestBody::collect_into` only, including body and owned trailer
storage. Requested bytes sum allocation sizes and full replacement sizes
on growth. The capacity columns sample `Vec::capacity()` after the zero
chunk, at trailer parser entry and exit, and on the cursor after collection.
Live scratch at trailer end equals the last two columns added together.
These numbers exclude allocator overhead and do not measure RSS.
Each CSV row reports per-collection values identical across 64 fresh
readers. The probe checks the body and ordered trailers after reading
the pipelined successor on all 1,280 iterations.

## Replay

From the repository root at the experiment revision, with source files
matching 6e6864e and rustc 1.101.0 on Linux x86-64, run

```sh
source env.sh
files=bench/representations/lifetime/rattle
out=$(mktemp -d)
python -B "$files/build.py" . "$out"
python -B "$files/check.py" .
python -B "$files/check.py" . --measure > "$out/memory.csv"
diff -u "$files/memory.csv" "$out/memory.csv"
```

The build produces uninstrumented `before/rattle` and `after/rattle`
for the shared [loopback driver](../run.py). Checks passed on each
variant, including 15 compatibility tests with the
[split and reuse cases](../../storage/rattle/checks.patch) and 20
public representation checks. Native Rattle and proof checks were
skipped during compiler bootstrap. Repeat both verdict builds,
the native client and server checks, and the paired loopback workload
before considering adoption. Measure native vector capacities separately
because the growth policy can differ.
