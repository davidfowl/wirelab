[Release criteria](../../../docs/READINESS.md#production-exit-criteria) · [Previous candidate](../5fcf11ef/)

# Server RC10

**Hold.** Freeze [b9923a213f3c5b19a75e137ca252a088fd195573](https://github.com/davidfowl/wirelab/tree/b9923a213f3c5b19a75e137ca252a088fd195573)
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
The C# assemblies include the revision. Require new build evidence
before crediting either of RC9's two scoped passes.

| Decision | What needs to happen on RC10 |
|---|---|
| HTTP behavior | Verify both builds against the public profiles and private route. |
| Proof coverage | Review the [remaining reader obligations](https://github.com/davidfowl/wirelab/issues/7#issuecomment-8254263500) and compiled links independently. The owners reconciled two records. That work added no proof. |
| Interoperability | Verify direct pairs, the nginx matrix and the next request. |
| Resources | Measure queues, workers, memory, sockets and recovery on the isolated origin. Preserve the [earlier misses](../97696b55/resources/level/). |
| Sustained service | Use a [separate driver](../../../bench/soak/origin/split/) for three starts at 100 and 200 offers/s plus stress at 400/s. Require [nginx costs](../../../bench/soak/origin/split/#what-did-nginx-cost) separately. |
| Operations | Check restart and both directions of rollback. RC6 is for rehearsal. Sustained rollback needs an approved fallback. |
| Reproducibility | Compare clean builds, check strict receipts, complete one uninterrupted clean run and attach independent release review. |

Blood remains in verification for [#436](https://github.com/davidfowl/wirelab/issues/436).
Native Rattle still needs the memory and progress checks at the
declared worker count. Neither inherits the C# decision.

## Which checks must run?

Codex `review24` independently checked the script split and Bash syntax.
Each of 130 assigned commands occurs once. All three machines run
the other lines. These hashes identify expected scripts only.

| Part | Assigned commands | Expected SHA-256 |
|---|---:|---|
| 1 | 44 | `dd2ad1bbed9c06ab7117ed667ad18e62abd4e6d21789e1bdeafa6880d2a42072` |
| 2 | 41 | `3f904ead13fcd13a409026dc2ff840b96baf1e4aa0a9573a1d9743ba7af5287c` |
| 3 | 45 | `8501e395ceecc0f24ed646ee785611f8c7b8f28865f9a277de08b3b14aa35e36` |
