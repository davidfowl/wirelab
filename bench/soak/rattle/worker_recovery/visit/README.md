# Does halving each worker visit's read buffer reduce quiet growth?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Previous partial and tiny misses](../prefix/)

## Expectation before testing

Change only the 8 KiB socket reader to 4 KiB at the start of a
listener visit. Retain the ordinary collector, the 8 KiB direct read
threshold and all public settings. Keep the 64 workers, 32 MiB admission
budget, 4 MiB request limit and the original one-byte, partial and
mixed traffic schedules. No warmup, forced release or extra quiet time.
Preserve the 10% quiet growth and startup plus 64 MiB peak limits,
all deadlines, refusals, errors and per-client progress checks.
Report CPU, client scheduling and GET p99 separately.

RFC 9112 §§2.2, 6.3, 7.1 and 9.3 require that the extra refills
preserve complete request lines, fields, body framing and successor
requests. Exercise valid lines and bodies across both refill sizes.
Keep the credit on paused uploads through completion, even when
another worker resumes the request. Reject promotion on any miss.

## Which bytes move?

Each accepted or resumed socket gets a fresh
[BufReader](https://github.com/davidfowl/wirelab/blob/3a5fdfa6/src/rattle/src/lib.rs#L947-L965).
A pool with 64 simultaneous visits can ask for 512 KiB of reader
storage at 8 KiB per visit or 256 KiB with [one line changed](four.patch).
That is a bound on these vectors, excluding bodies, other allocations,
metadata and retained allocator pages. Slots that are waiting without
workers do not each keep this reader. The [caller-supplied transport
paths](https://github.com/davidfowl/wirelab/blob/3a5fdfa6/src/rattle/src/lib.rs#L980-L1007)
are separate. Neither build changes them.

Read the pinned [Rattle constructor](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/io/buf_reader.rt#L43-L63).
It zeroes storage at construction, with a default capacity of 8,192.
A smaller reader may require more refills or visits when the
[worker saves an incomplete line](https://github.com/davidfowl/wirelab/blob/3a5fdfa6/src/rattle/src/room.rs#L375-L398).
The [ordinary collector](https://github.com/davidfowl/wirelab/blob/3a5fdfa6/src/rattle/src/request_body.rs#L127-L158)
offers a direct read only when both the body so far and the bytes left
in the current part reach 8 KiB. The window ranges from 8 to 64 KiB.
[Read with pending data](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/io/buf_reader.rt#L188-L226)
copies it first. With no pending data, either capacity permits bypass
for the direct window.

## How the sockets constrain the proof

[The probe](probe.py) starts one worker and uses five successive
connections. The first two exercise request lines and field lines at
4,095, 4,096, 4,097, 8,191 and 8,192 bytes before CRLF. Three more
cover fixed lengths, one chunk and chunks of at most 4 KiB, including
4 MiB bodies. The empty chunked payload uses only the terminator.
Each request carries a pipelined credit query. The client checks
the marker or body length and checksum, then all 4 MiB of credit
on the same socket, before sending the next pair. Each connection
finishes with EOF after a client half-close.

In a separate process from the timed trials, strace records the
positive TCP read sizes. The archive stores only the requested and
returned lengths. Because the worker is alone and a pair must finish
before the next starts, accumulated positive reads locate each pair
without using timestamps. The first calibration used the earlier
ordinary diagnostic with server timestamps. It handled all 52 pairs.
The actual comparison uses two newly built executables without those
timestamps, probes or collector changes.

[Replay](replay.py) regenerates each pair, checks its total length
and passes every span to [Visit.lean](Visit.lean). A non-capacity
offer must be inside the payload, with at least 8 KiB already
received and an offer of 8 to 64 KiB. This is impossible for the
4 KiB chunks. The theorem assumes accurate byte counts, sequential
input and faithful copying. The buffer-size alternative is deliberate.
At capacity 8,192 an offer of exactly 8,192 could be a refill or a
direct read. A wrong choice with the same counts could pass. The
suffix lemma assumes stream order and does not verify the parser.
Tested responses come from the live socket checks. Counts cannot
establish which payload bytes were copied or delivered.

[Changed spans](test_visit.py) test early direct selection, crossing
the end, a direct offer on small chunks, missing reads and oversized
returns. The model for [parked bodies](../room/eight/refund/parked/model/)
still applies to the unchanged handoff. It checks one worker,
two charges, both completion orders and one additional pause per
body under weak fairness. It omits syscall timing, competing workers
and arbitrary repeated pauses. The public credit control also runs
with four workers.

### What passed through the reader?

The [8 KiB build](eight.jsonl) and [4 KiB control](four.jsonl)
each consumed 13,882,612 input bytes in 52 pairs. All 104 replies
per build passed. Both [8 KiB](eight-credit.jsonl) and [4 KiB](four-credit.jsonl)
also passed the previous two-upload credit checks at one and four
workers. The table counts positive TCP reads. Each row includes
credit successors. Other syscalls and EOF reads are excluded.

|Traffic|8 KiB|4 KiB|
|---|---:|---:|
|Request lines|7|12|
|Field lines|7|12|
|Fixed length|101|119|
|One chunk|102|120|
|Chunks up to 4 KiB|578|1,143|
|Total|795|1,406|

Of the 611 extra reads, 565 came from the series of small chunks.
The 4 MiB body in a single chunk took 69 reads with 8 KiB storage
and 70 with 4 KiB. The same body split at 4 KiB took 517 and 1,030.
The underlying TCP schedule can produce different short reads on a
repeat. This measures the read path, without establishing CPU cost
or proving which vector owns any particular resident pages.

Codex `root` independently repeated the socket probe at c0cc595d from
an archived checkout on a different CPU using these same binaries.
Both the Python and Lean projections accepted 52 pairs and 13,882,612
bytes per build. The 8 KiB reader made 791 positive reads, 144 with
offers distinct from capacity. The 4 KiB reader made 1,406, with
150 distinct from capacity. All four early controls passed. This
repeats the socket checks and leaves the build and timed schedules
to be reproduced separately.

## Native recovery test

[The workload](measure.py) reuses the earlier [64-worker
controls](../allocation/measure.py) without the clock patch from
[the prefix trial](../prefix/). Each series starts with the original
reader, runs the smaller reader twice and returns to the original.
One-byte starts send a tiny chunked upload while holding the full
admission charge. Partial starts pause eight fixed and chunked
requests at one byte each while independent clients run. Both short
cases complete exactly 144 checked replies per launch. Mixed starts
use the original timed window, so completed counts vary. These
are finite comparisons on CPUs 2–4 of a shared Linux machine.

The [initial 12 starts](work/) missed quiet growth in one of two
ordinary tiny cases and neither 4 KiB case. To test the effect of
launch order, [eight more tiny starts](repeat/) repeated that order
and then began with the smaller reader. One more ordinary case
missed. Both comparisons exited 1. The table gives medians over
all six tiny starts for each build and individual results for the
other workloads. Quiet RSS compares the first period with the
largest later reading. The peak includes the active sampler.

|Work|Reader KiB|Quiet KiB|Peak / limit KiB|Server µs/reply|GET p99 ms|Driver CPU / runnable ms|
|---|---:|---:|---:|---:|---:|---:|
|Tiny median|8|3,702 → 4,004|4,004 / 67,184|1,115|31.24|94 / 21|
|Tiny median|4|3,552 → 3,754|3,754 / 67,180|1,300|31.01|89 / 18|
|Partial|8|26,236 → 44,156|44,156 / 67,184|6,069|32.63|287 / 110|
|Partial|4|34,744 → 40,868|40,868 / 67,180|4,710|40.91|222 / 233|
|Partial|4|27,312 → 40,088|40,088 / 67,184|5,603|31.84|370 / 54|
|Partial|8|35,352 → 62,588|62,588 / 67,184|6,185|33.90|285 / 114|
|Mixed|8|79,392 → 93,232|93,232 / 67,184|936|98.41|6,362 / 3,667|
|Mixed|4|47,460 → 69,164|69,164 / 67,088|1,024|106.60|6,255 / 3,379|
|Mixed|4|50,668 → 69,388|69,388 / 67,176|838|81.13|7,179 / 2,980|
|Mixed|8|96,344 → 109,204|109,204 / 67,188|828|51.39|6,724 / 3,173|

CPU covers server lifetime divided by checked replies. Driver
numbers measure the active client thread, with runnable wait
separate. GET p99 is the highest period p99. All steady clients
made progress, with at least 228 checked GETs each per mixed
period. The slowest mixed GET took 548.62 ms. Across 20 starts
there were 69,961 checked replies, 732 refusals, 240 cuts, 5,239
resets and zero observed reply errors. Every period returned the
full 32 MiB of admission credit.

**Keep the ordinary reader.** All four partial starts missed
growth. Every mixed start exceeded both growth and peak. The 4 KiB
reader reduced absolute mixed peaks but increased CPU per reply
and p99 against its neighbor in both orders. Its intermediate
position in the mixed series and variable completed work limit
attribution. The large RSS differences exceed the 256 KiB nominal
vector saving. This experiment does not identify the cause. The
[earlier collector and cleanup changes](../prefix/) and the separate
[deployment requirement](https://github.com/davidfowl/wirelab/issues/9)
remain open. No shared server code or defaults changed.

## Reproduce on Linux x86-64

The original native build uses [3a5fdfa6](https://github.com/davidfowl/wirelab/commit/3a5fdfa650239149fe2422b09ef6a2ecfc0a7fc8).
Use the pinned Rattle compiler at 3237c149. From the repository root,
with tools installed beside the checkout, set up an empty directory
per arm. Verify the executable matches its own verdict. The following
commands use full Bazel builds.

```bash
source env.sh
d=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
for arm in eight four; do
    mkdir "$out/$arm"
    git archive 3a5fdfa6 src/rattle | tar -xC "$out/$arm"
    if [ "$arm" = four ]; then
        git -C "$out/$arm" apply "$PWD/$d/visit/four.patch"
    fi
    (cd "$out/$arm/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    cmp "$out/$arm/src/rattle/bazel-bin/soak"{,.verdict}
done
eight="$out/eight/src/rattle/bazel-bin/soak"
four="$out/four/src/rattle/bazel-bin/soak"
```

The recorded builds reran the native http11 library from Interface
through Typing and the soak binary from Bodies through Verdict and
Publish in separate fresh trees. They used the [earlier audited
Bazel graph and unchanged component outputs](../size_class/#reproduce-on-linux-x86-64).
Only src/rattle/checks/window.rs and src/rattle/src/connection.rs
differ between 561e1983 and 3a5fdfa6 in src/rattle. Both new builds
include the [client update](https://github.com/davidfowl/wirelab/issues/328).
The graph was audited again. The compiler, graph extraction and
cached dependencies are trusted.

Capture in order. The probe needs strace with socket descriptor
decoding. The host denied namespace creation, so these captures used
dedicated loopback ports. A missed limit makes the live comparison
exit 1. Replay retains misses and checks the recorded verdict.

```bash
python tools/netns.py python -B -m "$m.visit.probe" "$out/run" "$eight" "$four"
for arm in eight four; do
    python tools/netns.py python -B -m "$m.room.eight.refund.parked.capture" Rattle "${!arm}" >"$out/run/$arm-credit.jsonl"
done
python tools/netns.py python -B -m "$m.visit.measure" "$out/run/work" --capture "$eight" "$four"
python tools/netns.py python -B -m "$m.visit.measure" "$out/run/repeat" --repeat --capture "$eight" "$four"
python -B -m "$m.visit.replay" "$out/run"
python -B -m "$m.visit.measure" "$out/run"
python -B -m "$m.visit.measure" "$out/run" --repeat
```

Run the archived checks without either executable.

```sh
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
python -B -m "$m.room.eight.refund.parked.model.check"
python -B -m "$m.visit.replay"
python -B -m "$m.visit.measure"
python -B -m "$m.visit.measure" --repeat
python -B -m unittest "$m.visit.test_visit" "$m.allocation.test_replay" "$m.prefix.test_prefix"
```
