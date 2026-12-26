# Compare four endpoint changes in native Rattle

[#306](https://github.com/davidfowl/wirelab/issues/306) follows the
experiments below. Use one checkout so unrelated changes in the C# and
Blood experiments cannot determine which Rattle trials can build.

| Trial | What changes | What to watch |
| --- | --- | --- |
| [Storage](../storage/) | Borrow contiguous field input during a visit and reuse name scratch | Single, absent, repeated and unused fields, 4 KiB values, mixed traffic |
| [Classification](../classification/) | Recognize the field name once | Lookalike names, long names, multiple sends and pipelining |
| [Fragments](../fragments/) | Prepare response bytes at registration | GET and HEAD, large replies, ordinary echo |
| [Lifetime](../lifetime/) | Transfer ownership of trailers | Empty, ordinary and 4 KiB trailers, fixed and mixed controls |

## Compare like with like

Build from a clean public revision. Apply each existing Rattle patch in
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
the harness. Native performance and proof results remain open.

After the listener change in #270 the fragment patch no longer applied.
The pending decimal change in #281 had the same effect on classification.
Removing one unchanged context line from each patch restored both across
the listener and length versions. The resulting trial sources on the
historical revisions were byte-identical to the old patched sources.
