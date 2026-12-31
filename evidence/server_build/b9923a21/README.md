[Release criteria](../../../docs/READINESS.md#production-exit-criteria) · [Previous candidate](../5fcf11ef/)

# Server RC10

**Hold at 1/7 for C#.** Freeze [b9923a213f3c5b19a75e137ca252a088fd195573](https://github.com/davidfowl/wirelab/tree/b9923a213f3c5b19a75e137ca252a088fd195573)
for the C# .NET 11.0.1 JIT [private origin](../../../bench/soak/origin/#private-origin-contract).
Keep four vCPUs, 512 MiB, no swap, a 96 MiB managed heap and 32 MiB
of upload credit. nginx 1.31.12 admits 56 requests against 64 origin
slots. Keep the existing pool settings and [release limits](../../../bench/soak/origin/#release-limits).

[Strict verification](https://github.com/davidfowl/wirelab/actions/runs/52970586029) · [Paired builds](https://github.com/davidfowl/wirelab/actions/runs/52970585990) · [Fresh rebuild](https://github.com/davidfowl/wirelab/actions/runs/52970640822)

## What changed since RC9?

**The Blood observer changed.** [RC9 stopped](../5fcf11ef/#why-did-the-blood-proof-check-stop)
on a producer that saved a decision before branching. The
[revised check](../../../tests/server/duplex/) passed the same local
export and a fresh one. Lean checked the unchanged decision. All 16
altered cases failed as expected. The observer controls now run before
the compiled check in every strict job.

Codex reviewers `review24` and `rc9_execution` independently matched
all 218 C#, 264 Blood and 202 Rattle input entries to RC9. Each count
includes the same 60 conformance files. Keep the [RFC dispositions](../1b9c934e/#which-requests-can-this-origin-accept),
the [trailer restriction](../5fcf11ef/interop/) and unchanged proof scope.
The C# assemblies include the revision. We checked the new files.

| Decision | What needs to happen on RC10 |
|---|---|
| HTTP behavior · pass | Both builds passed the public profiles and private route checks below. |
| Proof coverage | Review the [remaining reader obligations](https://github.com/davidfowl/wirelab/issues/7#issuecomment-8254263500) and compiled links independently. The owners reconciled two records. That work added no proof. |
| Interoperability | Verify direct pairs, the nginx matrix and the next request. |
| Resources | Measure queues, workers, memory, sockets and recovery on the isolated origin. Preserve the [earlier misses](../97696b55/resources/level/). |
| Sustained service | Use a [separate driver](../../../bench/soak/origin/split/) for three starts at 100 and 200 offers/s plus stress at 400/s. Require [nginx costs](../../../bench/soak/origin/split/#what-did-nginx-cost) separately. |
| Operations | The short checks passed. RC6 is for rehearsal. Sustained rollback needs an approved fallback. |
| Reproducibility | Compare clean builds, check strict receipts, complete one uninterrupted clean run and attach independent release review. |

Blood remains in verification for [#436](https://github.com/davidfowl/wirelab/issues/436).
Native Rattle still needs the memory and progress checks at the
declared worker count. Neither inherits the C# decision.

## Which C# files and behaviors repeated?

The [first run](archives.csv) and [fresh rebuild](rebuild/archives.csv)
matched all 54 C# file copies. Each of the four [kit builds](dotnet.json)
passed 3,908 schedules. The new [load application](load/dotnet.json)
uses the same library as the kit. [Lean](writer.json) checked EOFIL,
HeadEOF and WriterIL on that assembly with the [existing limitations](../#which-library-did-lean-check).

Both original builds passed [113 requests, 13 switch requests and 30
duplex pass lines](contracts/dotnet.json) each. Each run rejected 18
altered replies. Both passed 21 requests through nginx. At 64 occupied
slots the waiting GET took [293.76 ms](profile/dotnet-left.json) and
[290.92 ms](profile/dotnet-longer-right.json) from dial, including the
250 ms hold. The [nine upload stages](limits/dotnet.json) also passed.
Use the [archive procedure](../97696b55/results.md) at RC10 with
observer `52b66675`. These checks ran on private Linux loopback.

## What survived a restart?

[Failed bind](restart/dotnet.json) left the original upload intact.
Forced loss produced one 502 without retry. A fresh POST completed
586.57 ms after confirmed exit. The [local 503](interop/edge/dotnet.json)
and [upstream 503](outcomes/refusals-dotnet.json) counted zero and one
overloads at the origin. [RC6 to RC10](forward/dotnet.json) and
[RC10 to RC6](rollback/dotnet.json) each checked 112 uploads.
Vigil matched the [restart](restart/origin_restart.trace) and both
[forward](forward/dotnet.trace) and [rollback](rollback/dotnet.trace)
orders. Moving refill before drain failed both times. Follow the
[RC9 replay steps](../5fcf11ef/restart/#replay-the-checks) with RC10
records and revision. All 13 replay and counter tests passed.

## Which checks must run?

Codex `review24` independently checked the script split and Bash syntax.
Each of 130 assigned commands occurs once. All three machines run
the other lines. These hashes identify expected scripts only.

| Part | Assigned commands | Expected SHA-256 |
|---|---:|---|
| 1 | 44 | `dd2ad1bbed9c06ab7117ed667ad18e62abd4e6d21789e1bdeafa6880d2a42072` |
| 2 | 41 | `3f904ead13fcd13a409026dc2ff840b96baf1e4aa0a9573a1d9743ba7af5287c` |
| 3 | 45 | `8501e395ceecc0f24ed646ee785611f8c7b8f28865f9a277de08b3b14aa35e36` |
