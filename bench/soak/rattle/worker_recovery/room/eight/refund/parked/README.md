# Who owns the body reservation when a worker moves on?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Previous memory results](../interval/)

## Expected behavior before capture

Use the [buffered body policy](../../../../../../../../spec/CONNECTIONS.md#L754-L760).
RFC 9110 §10.1.1 requires a decision for an applicable Continue
expectation. WireLab chooses which bytes to charge and when to refuse.
RFC 9112 §9.3 requires consuming a request body or closing before reuse.

Start with 4,259,840 bytes. Reserve 65,536 for a fixed upload and the
whole 4,194,304 per-request limit for a chunked upload. Wait for one
100 Continue on each socket before sending that body. Send the first
8,192 fixed bytes before admitting the chunked upload. Leave both partial.
A bodyless GET must report zero free. A new one-byte upload must get
503 with zero length and close before any 100. Further body fragments
must leave zero free. Neither waiting request may release or reacquire
its credit when a worker returns to the listener.

Complete the uploads in each order. Require a 200 with the exact decoded
length and checksum. Follow each body on the same connection with a GET
for the available budget. Expect only the first charge back, then the
full capacity. Check successful drain. Use four workers for the common
case and repeat on one native Rattle worker with multiple connection
slots. The independent GETs must make progress while both uploads wait.
Keep the existing two-second adapter body deadline. No sustained run or
forced memory reclamation.

## The budget recovered on every socket. Resident memory still grew.

All eight [credit sequences](first.jsonl) passed. Reviewer
`native_build` reproduced all eight in [reverse completion order](review.jsonl)
from a separate archive of 945e0d1c on the same binaries.
Each adapter ran with four workers or slots. Native Rattle also passed with
one worker. The fixed body returned 65,536 bytes of credit. The chunked
body delivered only 98,304 bytes but returned the full 4,194,304.
A charge is an admission limit. It does not measure allocated pages.

We repeated the [finite recovery regression](../interval/#expected-behavior-before-capture)
on that same native Rattle executable. Keep the distinct eight-worker,
32 MiB budget, three waves per period, three periods per start and both
original peak plans. No settlement request. Both captures exited 1.
All 1,296 replies passed. No GET missed its two-second bound. All four
starts missed the 10% quiet growth limit. The first fixed peak also
exceeded startup plus 36 MiB by **76 KiB**. All stayed under startup
plus 64 MiB. Keep the [earlier misses](../interval/) too.

| Run | Quiet RSS, first → last (KiB) | Growth | Peak / smaller plan (KiB) | Server CPU per counted reply (µs) | Highest period GET p99 (ms) | Driver CPU / runnable wait (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [First, fixed](current/samples.csv) | 23,272 → 38,128 | 63.8% | 38,128 / 38,052 | 4,531.9 | 7.23 | 601.1 / 38.3 |
| [First, chunks](current/samples.csv) | 18,264 → 26,204 | 43.5% | 26,204 / 38,052 | 3,371.1 | 6.08 | 645.1 / 2.6 |
| [Repeat, chunks](current-review/samples.csv) | 20,324 → 25,712 | 26.5% | 25,712 / 38,052 | 2,688.7 | 4.61 | 406.5 / 8.8 |
| [Repeat, fixed](current-review/samples.csv) | 26,060 → 36,684 | 40.8% | 36,684 / 38,048 | 4,462.2 | 6.04 | 526.2 / 36.3 |

The memory runs restored all 32 MiB of logical credit at every quiet
sample. The measurements leave allocator retention, worker-local
storage and ownership of the last allocation open. We did not trace
which worker handled each fragment. With one worker, the independent
GET proves the reader yielded while its body was incomplete. With four,
a different worker could simply serve that GET. Neither schedule counts
parks or proves migration. No new cleanup rule follows from these runs.

## What can the checks distinguish?

[Capture](capture.py) withholds the last fixed byte and the final LF
of the chunked terminator. The seven readings are initial, after each
grant and prefix, after refusal, with both tails withheld, then on
each upload socket after its reply. A GET from a different socket
might race the last refund. The successor uses the same socket to
require the refund before reuse.

[Lean](Credit.lean) proves the credit arithmetic for arbitrary charges.
[Replay](replay.py) compares the recorded readings to the projection
for each completion order. The second zero after refusal repeats the
unchanged state. [TLC](model/) checks the one-worker transfer under both
admission and completion orders and retains five counterexamples.
The proofs assume stable charges, a shared counter, no overflow and
the specified transitions. They do not prove that the code implements
every transition, or cover cancellation, time bounds or RSS.

In [the implementation](../../../../../../../../src/rattle/src/lib.rs#L1180-L1226)
a new buffered body goes through `Reservation::take`. When collection
parts, the slot saves the body and cursor, and `keep` suppresses the
old guard's refund. A returning upload goes through
[`Reservation::resume`](../../../../../../../../src/rattle/src/lib.rs#L1012-L1021)
without debiting again. The reconstructed guard refunds on drop.

The [compatibility controls](controls.txt) exercise those sites in
disposable rustc copies. Dropping instead of keeping allowed the one-byte
request through. Omitting the final refund left zero free. Adding credit
and immediately taking it again still passed the one-worker schedule.
The worker cannot serve a probe inside that gap. A second worker could
compete for those bytes. The positive wire results establish only the
observed cuts. No production code was changed.

The short credit checks retain client wall time, thread CPU and runnable
wait in ns alongside process CPU for the server. They include startup
work after connecting. They do not rank server performance. The reviewer
reversed a client counter between trials and the original replay accepted
it. [Tests](test_parked.py) now require monotonic client counters across
both completion orders and Rattle placements within each invocation.

## Reproduce

From the repository root with Linux, the pinned TLC jar in TLC_JAR,
Lean 4.19.0 and the toolchains from env.sh, audit both archives. The
replay checks the observations and prints the original failures.
Only a successful capture counts as a passing run.

```sh
source env.sh
p=bench.soak.rattle.worker_recovery.room.eight.refund
d=bench/soak/rattle/worker_recovery/room/eight/refund/parked
python -B -m unittest "$p.parked.test_parked"
python -B -m "$p.parked.model.check"
python -B -m "$p.parked.replay"
python -B -m "$p.parked.replay" --reverse
```

Use sources at 64ea1c87 for all three adapters. Native Rattle 3237c149
used the [ordinary build procedure](../interval/#reproduce) on that tree.
The audited Bazel graph, cached standard library and eight unchanged
dependencies fed fresh library and adapter actions. The executable
matched the native verdict before and after each capture. Its SHA-256
was `b060e33415ee313d0180aa8ce8c884b88f60be50e14522beaa20e53d2c144a8d`.
A clean bootstrap remains under #11. Use Blood 0.0.19, .NET SDK 11.0.101
and runtime 11.0.1. Include Directory.Build.props for server GC.
The runner had four CPUs of quota. The host denied network namespaces.
We used exclusive ephemeral loopback ports and ran the captures serially.

```sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
dotnet build bench/soak/csharp -c Release
(cd bench/soak/blood && blood build -o soak)
exe=src/rattle/bazel-bin/soak
out=$(mktemp -d)
python tools/netns.py python -B -m "$p.parked.capture" Rattle "$exe" > "$out/first.jsonl"
python tools/netns.py python -B -m "$p.parked.capture" Blood bench/soak/blood/soak >> "$out/first.jsonl"
python tools/netns.py python -B -m "$p.parked.capture" 'C#' bench/soak/csharp/bin/Release/net11.0/Probe.dll >> "$out/first.jsonl"
pin=$(sha256sum "$exe" | cut -d' ' -f1)
status=0
python tools/netns.py python -B -m "$p.interval.listener" "$out/current" --capture "$exe" --sha256 "$pin" || status=$?
echo "$status" > "$out/current.status"
RUSTUP_TOOLCHAIN=nightly-2026-08-15 python tools/netns.py python -B -m "$p.parked.controls"
```

For the repeat, use a fresh directory and append `--reverse` to each
capture command and the listener command. Keep each version's hashes
and results separate. The compatibility controls do not qualify a
native binary. Sustained testing stays with overnight CI under #9.
