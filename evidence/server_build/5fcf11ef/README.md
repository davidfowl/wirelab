[Release gates](../../../docs/READINESS.md#production-exit-criteria) · [Previous candidate](../97696b55/)

# Server RC9

**Hold.** The source is [5fcf11ef45df59f7a0766c916a72c66eeee419c3](https://github.com/davidfowl/wirelab/tree/5fcf11ef45df59f7a0766c916a72c66eeee419c3).
On 31 December 2026 we requested [strict verification](https://github.com/davidfowl/wirelab/actions/runs/52943983785)
and [paired builds](https://github.com/davidfowl/wirelab/actions/runs/52943983811)
on that revision. Keep all archive results provisional until the
[three strict receipts](../#did-the-three-machines-verify-the-same-revision)
pass together. A clean uninterrupted run and independent review remain open.

## Why change candidates?

[RC8 failed strict verification](../97696b55/#why-did-part-1-stop).
The revised rustc test observer names the specific test and fails on
unrecognized output. Both tests passed locally. Preserve the unexplained
failure. No server timeout or pass threshold was changed to address it.

The first release target remains the C# .NET 11 JIT [private origin](../../../bench/soak/origin/#private-origin-contract)
behind nginx 1.31.12. Use the same [budgets](../../../bench/soak/origin/#release-limits)
on four vCPUs with 512 MiB, no swap, 64 slots, a 96 MiB managed heap
and 32 MiB of upload credit. The two RC8 decisions describe its binaries.
Recheck this revision before counting a decision here.

| Server | Relevant changes since RC8 | Release decision |
|---|---|---|
| C# | Library and load application sources match. Native AOT has additional checks. | Hold for the JIT archive checks, proof review, resources, sustained performance, operations and release review. |
| Blood | [Opt-in Linux abort](https://github.com/davidfowl/wirelab/commit/fcf922e4) and teardown tests changed. | Hold for [#436](https://github.com/davidfowl/wirelab/issues/436) and separate qualification. |
| Native Rattle | Library sources match. [The load application](https://github.com/davidfowl/wirelab/commit/b241af3c) changed how downloads wait. | Hold for memory and progress at the declared worker count. The rustc checks give no native verdict. |

Keep the [resource misses](../97696b55/resources/level/), [queue and
scheduling misses](../97696b55/resources/observed/) and [rollout misses](../97696b55/rollout/)
visible. Do the next sustained measurement with the [separate driver](../../../bench/soak/origin/split/).
RC6 remains a rehearsal partner. There is no approved fallback.

## What can we reuse?

Codex reviewer `review24` independently compared the frozen build inputs.
All 218 C# inputs matched RC8. In Rattle 201 of 202 matched. In Blood
243 were identical across 262 earlier and 264 new files. The 60 conformance
files, RFC audit, C# tests, Lean and TLC inputs, tool setup, CI workflows
and paced nginx template match. Carry the [RFC dispositions](../1b9c934e/#which-requests-can-this-origin-accept)
and unchanged proof scope forward. Recheck the changed duplex tests,
Vigil observations and links to compiled code.

The same reviewer checked the script split and Bash syntax. Each of 130
assigned commands occurred once. The remaining lines occur in all three
scripts. These hashes describe the expected scripts before execution.

| Part | Assigned commands | Expected SHA-256 |
|---|---:|---|
| 1 | 44 | `db4f10d09241224750508f4b61de4ae256aa46f02a85bfb0d270abc2c90d6755` |
| 2 | 41 | `5c209541f132b7458c403ee515fba0a43089c0f0f8f48ff04ecbb1b1b4789eca` |
| 3 | 45 | `9a3ca3563eecc03136b077903ca780027d5d78025f303f537e92a25773b8a056` |
