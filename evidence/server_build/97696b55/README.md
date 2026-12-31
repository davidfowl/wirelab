[Server candidates](../) · [Release gates](../../../docs/READINESS.md#production-exit-criteria)

# Server RC8

**Hold all three servers. Qualify C# first.** The source and workflow are
[97696b5577fd0298012d3521e4e7ba100a55830c](https://github.com/davidfowl/wirelab/tree/97696b5577fd0298012d3521e4e7ba100a55830c).
[Strict run 52917531915](https://github.com/davidfowl/wirelab/actions/runs/52917531915)
started on 31 December 2026. The parallel [paired builds](https://github.com/davidfowl/wirelab/actions/runs/52919282576) passed.
All results remain provisional until the strict checks pass.

[RC7 stopped in part 3](https://github.com/davidfowl/wirelab/actions/runs/52887059924).
The [corrected duplex check](https://github.com/davidfowl/wirelab/commit/61e4e11e)
distinguishes a silent close from a reply. The server sources under
`src/` are unchanged from RC7. This change cannot resolve Blood's
queued output after timeout.

[Six archive results](results.md) · [What carries forward from RC6](impact.md)

**C# passes two of seven private origin decisions.** Both builds
passed the HTTP behavior checks. The [interoperability results](results.md#can-these-clients-use-the-private-origin)
cover all nine pairs, the seven stores and the selected nginx route.
Six trailer-dependent requests failed outside this contract.
The other five decisions remain open.

### What did the follow-up checks establish?

- [Fresh builds](rebuild/) matched all 78 file copies across C#, Blood
  and native Rattle. The 18 direct pairings and Lean check of the
  archived C# writer passed again. [Independent execution](review/)
  reproduced 42 admission and pressure
  schedules on the three original kits.
- [At the 32 MiB upload limit](resources/), a competing GET succeeded.
  Cancelling one client returned exactly 4 MiB for a new request.
  The remaining resident memory still needs a sustained check.
- [An occupied port and a forced stop](restart/) left the incumbent
  serving the first upload, returned a proxy failure on the second,
  then served a fresh POST on the same port after restart.
- [Two C# rollout rehearsals](rollout/) checked every attempted
  request across four version changes. The driver skipped 64 of
  36,000 scheduled starts. Three of six windows missed the p99 budget.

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
| Blood | Hold on [#436](https://github.com/davidfowl/wirelab/issues/436). Releasing a worker does not bound how long queued bytes survive. The [opt-in Linux fix](https://github.com/davidfowl/wirelab/commit/fcf922e4) came after the freeze. |
| Native Rattle | Keep 64 workers in the current archive contract. That configuration exceeded the local RSS limit. [Eight workers with 64 slots](../../../bench/soak/origin/retained/rattle-eight/) fit the RSS limit but missed throughput and latency in 20 of 20 windows on shared hardware. The [later stalled-write change](https://github.com/davidfowl/wirelab/commit/b241af3c) also missed a short window. |

## What must pass next?

1. **[#11](https://github.com/davidfowl/wirelab/issues/11)** Verify all three
   [strict receipts](../#did-the-three-machines-verify-the-same-revision)
   from one successful attempt before accepting paired builds. Both
   copies passed the ordinary route checks and reported 14 completions
   with counters enabled. The [archive review](results.md#can-these-clients-use-the-private-origin)
   passed. The uninterrupted clean-host check and final review remain open.
2. **[#4](https://github.com/davidfowl/wirelab/issues/4) and [#9](https://github.com/davidfowl/wirelab/issues/9)**
   Check admission, resource recovery and all sustained windows on
   isolated hardware with the [separate driver](../../../bench/soak/origin/split/).
   Apply the [C# queue, descriptor and allocation budgets](../../../bench/soak/origin/#c-application-budgets).
   Preserve skipped offers and background errors. Stop if the host fails
   the resource check.
3. **[#10](https://github.com/davidfowl/wirelab/issues/10)** Use RC6 only
   for a version-swap rehearsal. Production needs an approved fallback
   and a successful drain, restart and rollback under load. None is approved.
4. **[#7](https://github.com/davidfowl/wirelab/issues/7)** Independent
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
