# What does the contiguous reader cost under native Rattle?

[Issue #316](https://github.com/davidfowl/wirelab/issues/316) isolates the
reader already on main. [The baseline](https://github.com/davidfowl/wirelab/commit/fc62fa15)
and [candidate](https://github.com/davidfowl/wirelab/commit/3df935bb) include
the same listener change. Only message.rs differs in the Rattle library.
The application, endpoint policy and response writer stay the same.

**Status** — Native measurements and verdicts are pending. The [earlier
allocation measurements](../) used rustc. The native server timing build
has no allocator meter. RSS and private dirty samples describe the process
after each workload, including any storage retained from preceding ones.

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

Start at the checkout containing this directory with the pinned toolchains
installed. The two source trees must be clean siblings of this checkout.
Run one comparison at a time with exclusive access to the Bazel paths
cache and loopback ports. Use tools/netns.py if supported. Pick two
available CPUs and supply a fresh output path.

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
