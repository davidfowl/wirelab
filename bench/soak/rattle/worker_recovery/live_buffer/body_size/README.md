# Does quiet growth require large bodies?

[#257](https://github.com/davidfowl/wirelab/issues/257) · [Earlier result](../first_slice/)

RFC 9112 §6.3 requires receiving the full declared length. Pause eight
fixed uploads just before their last byte. The local 32 MiB budget
must keep each full length charged until completion. Expect 32,736 KiB
free for eight 4 KiB uploads and zero for eight 4 MiB uploads. Keep
all eight vectors live across the same concurrent GETs. Check every
checksum and successor, then require full credit before release.

If the remaining 580–632 KiB of growth needs large payloads, reducing
them by a factor of 1,024 should bring the small case within the same
10% quiet limit. Compare absolute changes too. Keep connection counts,
worker count, peak allowance, deadlines and cold observations unchanged.

## Large bodies are unnecessary for the miss

**All 12 small-body starts exceeded 10% growth.** For 4 MiB uploads
all four starts that released memory after recovery missed too. The
eight passing starts kept about 36 MiB resident from the first quiet
reading. That larger denominator makes similar increases look small.

Each row covers four fresh processes across [the first capture](records/)
and [independent_wave's repeat](review/). Growth compares the first
quiet RSS with the higher of the next two. Control skips release, live
requests it while uploads wait, free requests it after the successors.

| Upload | Release | First quiet KiB | Increase KiB | Growth | Misses |
|---|---|---:|---:|---:|---:|
| 4 KiB | control | 3,944–4,392 | 688–1,124 | 15.7–28.5% | 4/4 |
| 4 KiB | live | 4,336–4,392 | 692–752 | 15.8–17.3% | 4/4 |
| 4 KiB | free | 3,940–4,392 | 688–1,136 | 15.7–28.8% | 4/4 |
| 4 MiB | control | 36,832–37,092 | 580–840 | 1.6–2.3% | 0/4 |
| 4 MiB | live | 36,936–37,092 | 580–736 | 1.6–2.0% | 0/4 |
| 4 MiB | free | 4,188–4,292 | 580–684 | 13.5–16.3% | 4/4 |

All 36 post-recovery release calls per size coincided with **zero RSS
change** for 4 KiB and **32,800 KiB less** for 4 MiB. Quiet RSS still
rose from the second to the third reading by 40–72 KiB for small
uploads and 4 KiB for large ones. The peak virtual size sampled in each
period rose between periods one and two in all 24 starts, then stayed
level. That says nothing about which pages were resident. Check which
workers see their first requests on this schedule next. [Earlier mixed
traffic](../../workers/#does-first-use-explain-the-mixed-workload) also
grew when every worker had already handled a request. Keep the original
cold limits. Three periods cannot establish continued growth or its cause.

## What did the server finish?

Each process ran three periods of three waves. Each wave kept 20
steady GET sockets and one probe socket, replacing all eight upload
sockets between waves. Both captures exited 1 for quiet growth.
All 7,776 counted replies passed. All 72 quiet checks saw the full
budget, two sockets and 67 threads. The maximum observed peaks were
5,096 and 37,672 KiB, below startup plus 64 MiB. The worst sampling
gap was 101 ms. Short peaks might have escaped sampling.

| Upload | Active server CPU µs per counted reply | Max client dispatch ms | Worst period GET p99 ms |
|---|---:|---:|---:|
| 4 KiB | 180.7–1,665.4 | 9.50 | 20.46 |
| 4 MiB | 3,169.7–10,906.1 | 8.00 | 13.18 |

Dispatch runs from scheduling to coroutine entry. GET time runs from
entry through the validated reply. With 60 such GETs per period the
reported p99 is the maximum. Server process CPU includes probes. The
denominator only counts uploads, steady GETs and successors. The wait
loops used 153 polls for small bodies and 260 for large ones. Checksums
also cover different byte counts. These are different workloads.

Reviewer `native_build` replayed the audited Bazel actions for Rattle
3237c149, rebuilding the library, adapter, proofs and matching compiler
verdict with the cached standard library and eight unchanged components.
The fixed and chunked route tests passed. Both captures used e71598d3
on the same host and executable in separate checkouts, with exclusive
ephemeral ports because namespaces were unavailable. This is a native
allocator diagnostic. It makes no release claim for ordinary Rattle,
Blood or .NET. The [overnight gate](https://github.com/davidfowl/wirelab/issues/9)
remains open.

## How to reproduce it

Use the Rattle sources at dfaa1b9e. In a separate native checkout apply
[the counter](../probe.patch), [the reservation](../first_slice/reserve.patch)
and [the additional size](sizes.patch) in that order. The last change
counts the small prefix too. No allocator or listener changes. Build
`:soak` with the pinned native toolchain. Use the [recorded digest](sha256)
only for the identical executable.

```sh
source env.sh
p=bench.soak.rattle.worker_recovery
d=bench/soak/rattle/worker_recovery/live_buffer
tmp=$(mktemp -d)
mkdir -p "$tmp/$d"
lean -DwarningAsError=true -o "$tmp/$d/Prefix.olean" "$d/Prefix.lean"
LEAN_PATH="$tmp" lean -DwarningAsError=true "$d/body_size/Credit.lean"
python -B "$d/model/check.py"
python -B -m unittest "$p.live_buffer.body_size.test_compare" "$p.live_buffer.test_replay"
for series in records review; do
  python -B -m "$p.live_buffer.body_size.compare" "$d/body_size/$series"
done
```

For a new capture, set `binary` to the native executable after verifying
its inputs and matching compiler verdict. Keep the digest with the data.
The workload returns 1 if any start misses. Replay checks the records
including the saved misses.

```sh
digest=$(sha256sum "$binary" | cut -d' ' -f1)
python -B tools/netns.py python -B -m "$p.fixed_length.routes" "$binary"
python -B tools/netns.py python -B -m "$p.live_buffer.body_size.compare" \
    "$tmp/new" --capture "$binary" --sha256 "$digest"
python -B -m "$p.live_buffer.body_size.compare" "$tmp/new" --sha256 "$digest"
```

The [TLA+ model](../model/) still counts grants, prefix copies, waiting
readers, held tails and refunds for eight equal lengths within one wave.
It needs no assumption that the grant exhausts the budget. [Lean](Credit.lean)
uses the prefix theorem and full-length accounting to reconcile the
copied bytes plus eight outstanding bytes with the observed free balance.
Neither establishes that source or machine code implements the model,
predicts RSS or bounds time. The checks on the patches and on every
probe, reply and successor supply the connection to this build.
