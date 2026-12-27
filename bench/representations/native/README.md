# Compare four endpoint changes in native Rattle

[#306](https://github.com/davidfowl/wirelab/issues/306) follows the
experiments below. [The decision](#repeat-on-one-cpu) uses both native runs. Use one checkout so unrelated changes in the C# and
Blood experiments cannot determine which Rattle trials can build.

| Trial | What changes | What to watch |
| --- | --- | --- |
| [Storage](../storage/) | Borrow contiguous field input during a visit and reuse name scratch | Single, absent, repeated and unused fields, 4 KiB values, mixed traffic |
| [Classification](../classification/) | Recognize the field name once | Lookalike names, long names, multiple sends and pipelining |
| [Fragments](../fragments/) | Prepare response bytes at registration | GET and HEAD, large replies, ordinary echo |
| [Lifetime](../lifetime/) | Transfer ownership of trailers | Empty, ordinary and 4 KiB trailers, fixed and mixed controls |

## Compare like with like

For the historical matrix, [build.py](build.py) reads the public Rattle
library from [e358916](https://github.com/davidfowl/wirelab/commit/e3589160e3c623fb9b7dd0a1c0a51f0aab2fd14b).
Its entire src/rattle tree is identical to both measurement checkouts,
a19ba1d for timing and dc6f22f for capacity. Pinning the build rules with
the library keeps later fixture exclusions out of the old target. A shallow clone may need
`git fetch --no-tags origin e3589160e3c623fb9b7dd0a1c0a51f0aab2fd14b`.
The builder checks that tree before staging it in a disposable directory.
This keeps #291's worker changes and #315's contiguous reader out of
both arms. #316 tracks the newer shipping reader. These comparisons
cannot establish how that reader performs in combination with #291.
Use the patches from this study checkout, including the two context
updates described below.

Apply each existing Rattle patch in
its own temporary tree. Verify the affected source files and generate
the same route declarations as the original experiment. Storage,
classification and lifetime share a byte-identical baseline. Fragments
adds the same routes to both builds. Six separate compiles produce eight
executable paths. This uses the existing **unproved O3 timing target**.
Production binaries and verification targets stay untouched.

Check each consumer before measurement. These checks include pipelined
route changes, selected field order, admission before a body, trailer
access and connection reuse. The fixed-response check compares bytes
apart from Date across both builds of the larger route set.

For each case launch a fresh process per build and warm up on 1,024
checked exchanges. Six alternating pairs use 64 connections for serial
and split, 128 for mixed storage and pipeline. Each connection carries
64 exchanges. Lifetime uses the six permutations of the trial and two
launches of the same baseline, including its own mixed case with 64
connections. The mixed drivers use two client threads. Split issues two
writes without assuming a TCP read boundary. In pipeline mode p99 runs
from the submission of a batch of 16 to the individual checked reply.

Report medians of process CPU per exchange, final RSS and private dirty
pages and client p99. Compute changes within each round before taking
the median. A lifetime comparison uses the mean of the two controls as
baseline and a win must beat both. Its gap measures the median relative
difference between controls. End RSS cannot measure allocations or peak
memory. Keep the rustc allocation observations in the original studies
separate from native results.

## Reproduce

Run from the repository root on Linux with the pinned tools. Keep the
Bazel paths output directory exclusive during builds. Use the repository
loopback launcher or reserve the ports exclusively if the host denies
namespaces. Choose available CPU numbers. Use a fresh output directory
for every independent repeat.

```sh
source env.sh
m=bench.representations.native
python -B -m unittest "$m.test_build" "$m.test_report" "$m.test_run"
out=$(mktemp -d)
python -B -m "$m.build" "$out"
taskset -c 3,4 python -B -m "$m.run" "$out"
python -B -m "$m.report" "$out"
```

The report requires eight complete CSVs with 450 rows across 35 workload
and mode combinations. It checks the engine, sample sizes, execution
order, valid costs and consistent response signatures. Use
`--check-only` on the runner to stop after the endpoint checks.

For a short **compatibility check only**, use a separate directory.

```sh
out=$(mktemp -d)
python -B -m "$m.build" "$out" --compat
taskset -c 4 python -B -m "$m.run" "$out" --compat --smoke
python -B -m "$m.report" "$out" --compat --smoke
```

The short run uses eight connections per process. At 64cd7ae and again at 5d1969a the
compatibility check completed 230,400 measured exchanges each time. This exercises
the harness. Native timing uses separate executables and has no proof verdict.

After the listener change in #270 the fragment patch no longer applied.
The experimental decimal reader in #281 had the same effect on classification.
Removing one unchanged context line from each patch restored both across
the listener and length versions. The resulting trial sources on the
historical revisions were byte-identical to the old patched sources.

## Which buffers grew?

[capacity_build.py](capacity_build.py) builds a second set of programs for
storage diagnostics. These programs never supply CPU, latency or RSS rows.
Each has the same five routes, including one fixed GET. The finite
[peer](Peer.rs.inc) submits one image to ServerProtocol, checks the normal
end of the session and returns the wire reply. The driver checks status,
Date, length, the expected trailer observation, body, close and EOF. A
signature compares the whole response except the timestamp across all
widths and builds. Width is the maximum number of bytes per transport read.

The pinned [tracer documentation](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/tools/tracer/README.md#limits)
warns that inlining hides calls in optimized builds. We read that limit
and the [baseline example](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/tools/tracer/tests/relay/trace_test.sh#L34-L35).
We did not run the tracer. Instead inspect the actual vectors in a
disposable copy at the end of each line or when ownership changes.
The [native input buffer](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/library/third_party/rust/std/src/io/buf_reader.rt)
has room for each of these complete requests.

[Compatibility observations](compat-capacity.csv) on the e358916 sources
with rustc 1.101.0 (4fe83d837), reproduced byte for byte over two runs of 150 exchanges each.

* For a selected 4 KiB value at width 8,192, head scratch fell from
  4,105 B to zero. Both handlers still received a vector with 4,096 B
  capacity. For an ignored 4 KiB value, scratch fell from 4,103 B to
  zero with no value retained. The trial always has a 32-byte inline
  array for a name. An ignored 512-byte name needed 512 B in a separate
  vector. The original line capacity was 515 B.
* At width 64 the selected field needed 5,504 B of line capacity either
  way. With one byte per read both used 8,192 B. The long-name case at
  width 64 kept the same 744 B of scratch *plus* 512 B for normalization.
  The classification change kept the original vector capacities.
* Transferring the last chunk line moved 8 B into trailer parsing.
  An empty section avoided a new buffer in both versions. For the
  11-byte note line the moved buffer grew to 16 B. Fresh scratch used
  11 B while the chunk reader still held 8 B. The published value
  occupied 3 B either way. The prepared descriptor was 56 B per fixed
  route before any allocator overhead.

The CSV columns ending in copied count bytes staged in line scratch,
excluding CRLF, reallocation traffic and any separate name normalization.
Head and end capacity are the last capacities in their respective sections.
The short and long name columns cover head scratch only. Selected and
trailer capacities sum the value vectors only. Body capacity is observed
before the echo takes ownership. A moved buffer is the same storage seen
at the preceding chunk boundary. Don't sum these columns to estimate peak
or total heap bytes. The vectors' own metadata, outer collections, routing,
protocol-only fields, transport and diagnostics are outside those counts.

```sh
source env.sh
m=bench.representations.native
out=$(mktemp -d)
python -B -m unittest "$m.test_capacity"
python -B -m "$m.capacity_build" "$out/compat" --compat
python -B -m "$m.capacity" "$out/compat" --compat > "$out/compat-capacity.csv"
python -B -m "$m.capacity_build" "$out/rattle"
python -B -m "$m.capacity" "$out/rattle" > "$out/native-capacity.csv"
```

The [native capacity run](native-capacity.csv) reproduced all 150 rows
byte for byte on a second invocation. The reply signatures, line scratch,
copied bytes, chunk and body capacities, inline array and descriptor sizes
match the compatibility observations. The small selected values differ.
One three-byte field has 8 B of native vector capacity and two have 16 B
in total. The native trailer value also has 8 B, bringing the pair with
a 4 KiB value to 4,104 B. The compatibility observations are 3, 6, 3 and
4,099 B respectively. Extrapolating the rustc allocator numbers to native
Rattle would undercount these small vectors.

Run the two native commands after the timing builds release the Bazel
output directory. For a repeat, rerun only the last command into a new
file and compare both captures with `cmp`.

## Native timing on the historical listener

[Two-CPU samples](two-cpus/) cover 2,187,264 checked exchanges. Use
`python -B -m bench.representations.native.report bench/representations/native/two-cpus`
from the repository root. The client and server could each run on CPU 3
or 4. Six rounds yielded 450 observations. The timing check
uses the same binary for the storage, classification and lifetime baselines.
Each trial has its own executable. The fragments comparison uses matching
extra routes on both sides.

| Trial and workload | Paired CPU | CPU wins | Final RSS KiB | Paired p99 |
|---|---:|---:|---:|---:|
| Borrow, ignored 4 KiB | −20.7% | 5/6 | 976 → 1,008 | 0.0% |
| Borrow, single value | +7.7% | 2/6 | 958 → 976 | +3.2% |
| Borrow, two clients | +11.1% | 1/6 | 1,066 → 1,054 | −3.3% |
| Classify, 32 fields | −26.9% | 6/6 | 954 → 962 | −1.3% |
| Classify, 32 fields pipelined | −9.7% | 5/6 | 970 → 968 | +8.1% |
| Classify, similar names pipelined | −9.1% | 6/6 | 952 → 952 | −1.8% |
| Classify, long names pipelined | +2.9% | 2/6 | 956 → 956 | +18.3% |
| Prepare, small GET pipelined | −3.6% | 3/6 | 968 → 1,032 | +4.0% |
| Prepare, large reply | +6.8% | 2/6 | 970 → 972 | +7.8% |
| Transfer, ordinary trailer | −7.1% | 3/6 | 982 → 952 | −2.4% |
| Transfer, wide trailer | +8.5% | 2/6 | 990 → 964 | −3.0% |

These changes vary with the workload. On the ordinary trailer the two
unchanged controls had a 39.6% median CPU gap. Even the fixed-body control
in that study had a 61.0% gap. On the prepared routes the unrelated
chunked echo changed by −10.5% in CPU. We repeated the comparison under a different scheduling condition.

## Repeat on one CPU

[The repeat](one-cpu/) pinned both sides to CPU 4, using fresh processes
and the [same executable bytes](executables.sha256) as the first pass.
Each pass checked 2,187,264 measured exchanges. All 27 workload signatures
agreed across both schedules. The table compares median within-pair
CPU changes. The last two columns show paired changes on the repeat.
The raw files retain every sample.

| Workload | Two CPUs | One CPU | RSS | p99 |
|---|---:|---:|---:|---:|
| Borrow, ignored 4 KiB | −20.7% | +0.9% | −0.6% | −9.9% |
| Borrow, short required field | +7.7% | +36.0% | +3.3% | +28.3% |
| Borrow, two clients | +11.1% | −3.5% | +0.7% | −14.5% |
| Classify, 32 fields | −26.9% | −12.6% | −5.3% | +13.5% |
| Classify, 32 fields pipelined | −9.7% | −5.2% | −2.9% | +4.1% |
| Classify, similar names in split writes | −10.2% | −6.9% | −0.2% | −19.7% |
| Classify, 4 KiB | −31.2% | +31.0% | −0.4% | +82.4% |
| Prepare, small GET pipelined | −3.6% | −8.3% | −1.8% | −29.6% |
| Prepare, HEAD | −2.4% | +12.7% | +3.4% | +6.4% |
| Transfer, ordinary trailer | −7.1% | −8.3% | −2.7% | −31.8% |
| Transfer, wide trailer | +8.5% | −12.2% | −1.7% | +17.6% |

* **Borrowing** saves line storage when a complete field is available.
  Keep the lifetime boundary at the visit. The handler still owns any
  selected data. The memory saving disappears on one-byte reads. Use
  [#316](https://github.com/davidfowl/wirelab/issues/316) for the shipped
  reader and listener combination. Do not apply this older patch again.
* **Classification** is worth retesting for field-heavy work. Both runs
  saved CPU on 32 fields. Both increased p99 on the pipeline. A single
  wide field reversed direction. Hold the prototype until a buffered
  comparison isolates name cost on the current reader and a mixed test
  reproduces the gain without hurting the tail.
* **Prepared fragments** add permanent per-route storage. Pipelined GET
  won just three of six pairs on each run. HEAD and the large reply
  changed direction. Keep the existing response writer.
* **Trailer ownership** saves one live buffer but can force immediate
  growth. The two original processes differed by 44.5% in CPU on the
  ordinary trailer in the repeat. The trial beat both in just one round.
  Keep the current ownership rule. Reconsider if profiles show frequent
  nonempty trailers short enough to fit the transferred vector.

To repeat the CPU placement test, use the first run's output directory
from the commands above. Copy just the executables to a fresh directory
and rerun the checks. The recorded digests identify the measured builds.
A different toolchain or source tree can produce different executables.

```sh
again=$(mktemp -d)
for study in storage classification lifetime fragments; do
  for side in before after; do
    mkdir -p "$again/$study/$side"
    cp "$out/$study/$side/native" "$again/$study/$side/"
  done
done
taskset -c 4 python -B -m bench.representations.native.run "$again"
d=bench/representations/native
python -B -m bench.representations.native.report "$d/two-cpus"
python -B -m bench.representations.native.report "$d/one-cpu"
```
