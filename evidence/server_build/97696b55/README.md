[Server candidates](../) · [Release gates](../../../docs/READINESS.md#production-exit-criteria)

# Server RC8

**Hold all three servers. Qualify C# first.** The source and workflow are
[97696b5577fd0298012d3521e4e7ba100a55830c](https://github.com/davidfowl/wirelab/tree/97696b5577fd0298012d3521e4e7ba100a55830c).
[Strict run 52917531915](https://github.com/davidfowl/wirelab/actions/runs/52917531915)
was requested on 31 December 2026. Paired builds may run in parallel.
All results remain provisional until the strict checks pass.

[RC7 stopped in part 3](https://github.com/davidfowl/wirelab/actions/runs/52887059924).
The [corrected duplex check](https://github.com/davidfowl/wirelab/commit/61e4e11e)
distinguishes a silent close from a reply. The server sources under
`src/` are unchanged from RC7. This change cannot resolve Blood's
queued output after timeout.

[First four archive results](results.md) · [What carries forward from RC6](impact.md)

**C# passes the private server HTTP behavior checks.** Both copies
passed the six profiles and both probes, the RFC and duplex checks,
the real nginx application route and the one-second waiter check.
The remaining six decisions are open. The mixed-version check used
RC6 Rattle. It cannot qualify a third RC8 build.

## Which origin are we qualifying?

Use the [fixed workload and limits](../../../bench/soak/origin/#release-limits)
behind [nginx 1.31.12](../1b9c934e/interop/SHA256SUMS). Keep the driver
and proxy outside the four-vCPU, 512 MiB origin. Use 64 connection slots,
32 MiB of upload credit and the [paced configuration](../../../bench/soak/origin/paced.conf.in).
The first release decision is for one private origin. Keep all three
languages in verification and record a separate decision for each.

| Server | Decision and next check |
|---|---|
| C# | Use .NET 11 JIT with SDK 11.0.101. The [paired build](../soak.py) checks the exact managed library and symbols in both load applications. Native AOT needs separate provenance. Both archive copies passed the [one-second waiter check](results.md). Preserve the [earlier 1,431 ms miss](../../../bench/soak/origin/slots/) for the sustained review. |
| Blood | Hold on [#436](https://github.com/davidfowl/wirelab/issues/436). Releasing a worker does not bound how long queued bytes survive. Require a supported way to abort and a passing teardown check. |
| Native Rattle | Keep 64 workers in the current archive contract. That configuration exceeded the local RSS limit. [Eight workers with 64 slots](../../../bench/soak/origin/retained/rattle-eight/) fit the RSS limit but missed throughput and latency in 20 of 20 windows on shared hardware. Neither run qualifies a release. |

## What must pass next?

1. **[#11](https://github.com/davidfowl/wirelab/issues/11)** Verify all three
   [strict receipts](../#did-the-three-machines-verify-the-same-revision)
   from one successful attempt before accepting paired builds. Require
   both copies to pass the ordinary route checks and report 14 completed
   exchanges with counters enabled. Keep the uninterrupted clean-host
   check and independent archive review open.
2. **[#6](https://github.com/davidfowl/wirelab/issues/6) and [#8](https://github.com/davidfowl/wirelab/issues/8)**
   Run all six public server profiles and the reference and nine-pair
   matrix. Verify the [private route contract](../../../bench/soak/origin/#private-origin-contract)
   through nginx on the actual applications. Record the next exchange or
   close. The RC6 framing observer replaced the application.
3. **[#4](https://github.com/davidfowl/wirelab/issues/4) and [#9](https://github.com/davidfowl/wirelab/issues/9)**
   Check admission, resource recovery and all sustained windows on
   isolated hardware. Preserve skipped offers and background errors.
   Stop if the host fails the resource check.
4. **[#10](https://github.com/davidfowl/wirelab/issues/10)** Use RC6 only
   for a version-swap rehearsal. Production needs an approved fallback
   and a successful drain, restart and rollback under load. None is approved.
5. **[#7](https://github.com/davidfowl/wirelab/issues/7)** Independent
   review of the proofs and shipped readers and writers remains mandatory.

## Strict verification inputs

The [expanded Native AOT checks](https://github.com/davidfowl/wirelab/commit/281b909b)
landed after the freeze. They are outside this run. From the pinned
checkout, generate each script with `python3 -B -m scripts.ci.verify_part 1/3`,
substituting the part number. Codex reviewer `gate_review` reproduced
the digests and counts from a fresh export and checked Bash syntax.
These are expected inputs. Only the job receipts can show what ran.

| Part | Commands assigned only here | Expected script SHA-256 |
|---|---:|---|
| 1 | 44 | `e96b2eac626bb0dd2af5e8778c61f8f4887b66ac43a36bbba43eb8122111f985` |
| 2 | 41 | `d9b26dd29ca1548b0aa72bc7cf457389df6a07af484d8ea22ed540a7a974680a` |
| 3 | 45 | `fa8228f4af4c721e6980df1a60537e2d4935eb345420c8b4f1800276a4947f79` |
