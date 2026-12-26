# Who owns the spare byte?

[#158](https://github.com/davidfowl/wirelab/issues/158) tests a local choice in [#4](https://github.com/davidfowl/wirelab/issues/4). For a buffered upload the server reserves the declared length or, for chunked framing, the maximum decoded size. That charge stays until output ends. RFC 9110 §10.1.1 gives the client a way to observe the decision before sending content. The four-byte budget is a test setting.

## Walk through the exchange

Private copies of the handler applications (first measured at 8353e96) raise the per-request limit from three bytes to four. The shared capacity stays at four. Every primary POST has the same decoded body, `abc`. The fixed request declares three. The chunked request sends `a` and `bc` as separate chunks.

1. Wait for 100 Continue. Before sending content, try separate one- and two-byte requests, finishing each before the next.
2. Send the body. Wait for 200 and the first response byte, `a`. Repeat both probes while the producer waits on the application gate.
3. GET /release. Require `bc` followed by EOF on /hold. On /hold-fail the producer fails after commitment, so require EOF with no more bytes.
4. Hold a fresh four-byte request after 100. One more byte must get 503. Finish the four bytes and verify the echo and EOF. This checks for an extra refund as well as a leak.

The probe sends content only after 100, then requires a 200 echo. A refusal must close after an empty 503. The pair below lists the one-byte status first.

| Request | Before decoding | Paused output | After release, new four-byte grant plus one |
|---|---|---|---|
| Fixed, both builds | 100, 503 | 100, 503 | 503 |
| Chunked, original | 503, 503 | 503, 503 | 503 |
| Chunked, early refund | 503, 503 | **100**, 503 | 503 |

[Blood](blood.jsonl) and [.NET 11](csharp.jsonl) reproduced every row on both endings. Each build first passed the [32 competing pairs and paused fixed writer](../../../library/admission.py) with these limits. The altered library returns one byte after chunk decoding, then releases only the remaining three at teardown. The two-byte probe and final refund both miss it. The one-byte probe finds it. Neither language needed a server fix.

[Blood](blood.py) changes the amount released by the deferred return. [C#](csharp.py) replaces the reservation before dispatch. The first C# attempt rebuilt the consumer against the altered library and changed both hashes. The recorded run builds the consumer against the original and replaces just Http11.dll, verifying identical Checks.dll hashes. [Native Rattle](rattle.py) stages a private Bazel build with an adjusted drop charge for the control and compares the executable to its verdict.

## Check the argument

[Residual.lean](Residual.lean) proves how adjacent grants and refusals determine the free amount. This assumes a stable primary charge, no unrelated callers, complete return by each successful probe and decisions based only on available capacity. Other causes of 503 or transient changes between observations could escape. The proofs concern arithmetic, without a compiler correspondence proof.

[Short.tla](Short.tla) starts after Continue, with one writer and serialized probes in either order, no arrivals and weak fairness for the writer and probes. It combines both output endings into one teardown. TLC checks accounting, sampled status codes, deadlock and eventual full release. The original passes in 22 distinct states. With the paused one-byte check omitted, early refund passes in 24. Restoring that check gives a counterexample after 12 distinct states. Both probes are refused before decoding. Decode leaves three held. The paused writer then permits one byte. The sockets exercise this order with separate success and failure paths.

## Reproduce from the repository root

Use the project toolchain and a fresh output directory. Build commands use the repository lock on ports 18106–18108. This host denied network namespaces. Replay checks status histories and hash relationships. A comparison with a trusted capture separately checks build identities. The compact records omit raw bytes, so rerun the socket commands to check the actual exchange.

```sh
source env.sh
pkg=tests.server.admission.short_chunks
dir=tests/server/admission/short_chunks
python -m unittest "$pkg.test_run"
lean "$dir/Residual.lean"
python -m "$pkg.model"
work=$(mktemp -d)
for name in csharp blood rattle; do
    capture="$dir/$name-170cfff.jsonl"
    python -B -m "$pkg.run" "$name" --replay "$capture"
    python -B -m "$pkg.run" "$name" --keep "$work/$name.jsonl"
done
# Compare a repeat with the same source, compiler and build layout
python -B -m "$pkg.run" rattle --replay "$work/rattle.jsonl" --reference "$dir/rattle-170cfff.jsonl"
```

Reviewer `replay151` independently rebuilt 7060a62. Blood and C# captures including hashes matched byte for byte. Three unit tests and five Lean theorems passed. Replay rejected 112 altered observations but accepted a consistent swap of baseline and mutant hashes. Use a separately trusted file with `--reference` to catch this substitution. A changed compiler, layout or source can also change build identities. The TLC model was added after that review.

### Rechecking the idle cancellation change

After merging 6cb6bce into this branch at aea44ea, [the refreshed .NET capture](csharp-refresh.jsonl) retained every decision and both response endings. Both library hashes changed with the reader. The consumer hash also changed across revisions, remaining identical within each pair. The refreshed Blood capture matched byte for byte. The checked native sources and adapter inputs were unchanged from 7060a62. These cases have no idle retirement during the pause and cannot qualify #157 under busy-client load.

### Before and after request field selection

The following captures use the test adapters on this branch with the library
sources at each linked revision. Each cell contains the original and the
early-refund control. The four schedules per build cover both framings and
both response endings.

| Library sources | .NET 11 | Blood | Native Rattle |
| --- | --- | --- | --- |
| [46e8eb6](https://github.com/davidfowl/wirelab/tree/46e8eb6/src) | [pair](csharp-46e8eb6.jsonl) | [pair](blood-46e8eb6.jsonl) | [pair](rattle-46e8eb6.jsonl) |
| [170cfff](https://github.com/davidfowl/wirelab/tree/170cfff/src) | [pair](csharp-170cfff.jsonl) | [pair](blood-170cfff.jsonl) | [pair](rattle-170cfff.jsonl) |

The first .NET refresh timed out building the control at 240 seconds
while other compilers ran. Both builds completed with separate CPU affinity
and the original timeout. The successful baseline matched the first capture.

A cold Rattle build was stopped during standard library compilation.
With limited disk space we ran the audited Bazel actions in memory-backed
directories, using the pinned compiler at
`3237c1496bb7566637d2bacf51c67d8c984d4e56`
(SHA-256 `f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0`)
and cached standard library outputs. We rebuilt the eight component
libraries once and checked their sources were identical before reuse.
Each variant went through library typing, handler theorem, verdict and
publication. Every executable matched its verdict. We passed those paths
to the normal socket observer. Repeating with the same binaries checks
repeatability of the observations. Clean build reproducibility remains open.
