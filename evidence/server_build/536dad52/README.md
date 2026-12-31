[Release builds](../) / [Verification #11](https://github.com/davidfowl/wirelab/issues/11)

# Server RC7

[Strict verification failed in part 3](https://github.com/davidfowl/wirelab/actions/runs/52887059924).
Keep this result. [RC8](../97696b55/) includes the corrected duplex check.

**Hold all three servers.** The 31 December 2026 review covers
[536dad52d22bb6bd1b479d26f1bbce5f33a8fa2f](https://github.com/davidfowl/wirelab/tree/536dad52d22bb6bd1b479d26f1bbce5f33a8fa2f).
The target is a private HTTP/1.1 origin behind nginx with four vCPUs and
512 MiB per origin. None has sustained evidence on that profile or an
approved rollback build. A successful verification run alone cannot lift
the hold.

## Decision by server

| Server | Decision | What still needs an answer |
|---|---|---|
| C# on .NET 11 | Hold | The [first waiter](../../../bench/soak/origin/slots/) took 1,431.28 ms against a 1,000 ms limit. Its driver read two replies sequentially. A [later trace](../../../bench/soak/origin/slots/#where-did-the-c-waiter-spend-its-time) separated release and acceptance by 0.135 ms. It cannot explain the earlier miss. |
| Blood | Hold | After timeout, [paused readers](../1b9c934e/producers/) could still read over 3.7 million bytes each. Workers returned. [Blood 0.0.19 lacks a supported abortive close](../../../spec/TEARDOWN.md#what-if-we-give-up-on-a-reply). [#436](https://github.com/davidfowl/wirelab/issues/436) remains open. |
| Native Rattle | Hold | The [earlier 64-worker run](../../../bench/soak/hours/rattle-f35315b7-4h.csv) peaked at 99.4 MiB against its 65.7 MiB RSS allowance. The [later pass](../../../bench/soak/hours/rattle-4884ec8d-4h.csv) used eight workers. Both allowed 512 connections. At [64 slots on a development build](../../../bench/soak/origin/slots/#how-many-workers-does-a-64-slot-origin-need), 64 workers exceeded the RSS limit by 5,624 KiB. Eight stayed within it. Qualify the chosen settings on release binaries. |

These are unresolved observations from earlier builds. The
[new local results](#did-freeing-one-slot-let-the-waiting-get-finish) below
cover one specific admission schedule. They cannot establish a latency
distribution or the lifetime of queued response bytes.

## What keeps each gate open?

| Gate | Evidence needed for this release |
|---|---|
| [#6 HTTP behavior](https://github.com/davidfowl/wirelab/issues/6) | Run the public server suite on the RC7 archives. Decide whether the private origin may [reject chunk extensions and empty transfer-coding list members](../1b9c934e/#which-requests-can-this-origin-accept). |
| [#7 Proof review](https://github.com/davidfowl/wirelab/issues/7) | The independent owner still needs to sign off on the connection between proofs and the shipped readers and writers. |
| [#8 Interoperability](https://github.com/davidfowl/wirelab/issues/8) | Repeat the supported routes on RC7. [RC6 passed nine nginx echo pairs](../1b9c934e/interop/). Six uploads lost required request trailers and 16 of 18 Upgrade echoes ended short after early FIN on other proxy routes. The [load template](../../../bench/soak/origin/paced.conf.in) exercises neither guarantee. |
| [#4 Resource bounds](https://github.com/davidfowl/wirelab/issues/4) | Resolve the observations above and check pressure, deadlines and recovery on the release binaries. |
| [#9 Sustained service](https://github.com/davidfowl/wirelab/issues/9) | Confirm the [proposed budgets](../../../bench/soak/origin/#release-limits) and run the mixed workload with a separate driver. The local group was shared, with five effective CPUs, a four-core quota and a 16 GiB limit. No qualifying run took place. |
| [#10 Operations](https://github.com/davidfowl/wirelab/issues/10) | Approve a fallback and exercise both directions under load. The [336 RC6 uploads](../1b9c934e/reload/) used two copies of the same version. |
| [#11 Reproducibility](https://github.com/davidfowl/wirelab/issues/11) | Check the strict receipts, paired builds and both archive roots, then obtain independent artifact review. The [single clean-host run](../1b9c934e/review/#would-a-single-hosted-job-fit) remains outstanding. |

## Did freeing one slot let the waiting GET finish?

**Yes on each development build.** Each host acknowledged 64 uploads
and waited for the bodies. A new GET had to stay quiet for 250 ms. The
driver sent the first body, read both replies concurrently, finished the
other uploads and queried the free credit. All three restored 32 MiB and
reported exactly 66 completed exchanges after drain. Every other outcome
count was zero.

| [Observed times](slots.jsonl) | First upload after trigger | GET after trigger | GET from dial, including quiet time |
|---|---:|---:|---:|
| C# | 23.500 ms | 29.384 ms | 280.611 ms |
| Blood | 1.030 ms | 4.585 ms | 257.187 ms |
| Native Rattle | 0.493 ms | 0.796 ms | 251.931 ms |

The trigger is when the driver starts sending the first body. Both
replies after the trigger and the full dial-to-GET interval had to stay
below one second. The driver could not see exactly when the server freed
the slot.

One attempt per host on private Linux loopback, CPUs 0 and 1, without
nginx. The [slot check](../../../bench/soak/origin/slots.py) and
[launcher](../../../bench/soak/origin/admission.py) matched the frozen
sources. With the development applications built, use
`origin_server(name, 64, run.BUDGET, connections=64, totals=totals)`
with an empty dictionary. Run `slots.check(port, 64, 64, row)` with the
existing ten-second driver guard. Check totals only after the server
context exits. The counts include the waiting GET and the credit query.

The [records](slots.jsonl) include the program hashes checked before
and after each run. C# used .NET 11.0.1 with `DOTNET_PROCESSOR_COUNT=2`.
Its assemblies embed the earlier revision `5239e813`. The native Rattle
program matched its verdict. These local programs have no paired RC7
build provenance.

Codex reviewers `release_resources` (C#), `release_compat` (Blood) and
`release_build` (native Rattle) checked the records independently.
The reviews cover the saved evidence. They do not certify release files.

## Verification status at the decision

[Attempt 1](https://github.com/davidfowl/wirelab/actions/runs/52887059924)
started with `keep_going=false`. All three jobs were running at 04:30 UTC
on 31 December. No strict pass or paired RC7 build was recorded.
Require all three strict parts to pass before starting paired builds.

## Why another candidate?

The [RC6 libraries](../1b9c934e/outcomes/) could count exchanges, but
their load applications never reported those counts. RC7 changes the
three load applications and the checks around them. The server library
sources are unchanged. New release builds must pass the ordinary route
mix and [report exactly 14 completions](../#which-program-receives-the-mixed-traffic)
on both copies. The [local admission results](../../../bench/soak/origin/#did-the-origin-count-the-refusal)
cover one build per language.

## Which scripts should the reviewer expect?

The [splitter](../../../scripts/ci/verify_part.py) now distributes the
longest checks first. We generated these expected script digests from
the pinned checkout before dispatch. Counts exclude work repeated on
all three machines. Compare the downloaded scripts' recorded hashes
and checkout identities using the [strict log reader](../strict.py).

| Part | Commands assigned only here | Expected script SHA-256 |
|---|---:|---|
| 1 | 44 | `f76c9a2106223d6d2880f89424cb4757133419d3c8e5f71031fa268a90806369` |
| 2 | 41 | `3d348db035731199841142c2af9b1700bf76ba7f62ca1db130373b6815555c14` |
| 3 | 45 | `4757cbaf977a109ec0c03607355507d57a1a8e2129994567467e4f2c96d7e9e2` |

## What can we compare with RC6?

The original [RC6 load archives](../1b9c934e/archives.csv) use 64 slots,
32 MiB of upload credit and 64 workers for Blood and native Rattle.
These match the proposed RC7 commands without `--outcomes`. Keep
counters off on both sides of a local version swap. A trial requiring
counter collection must reject RC6 before launch. RC6 remains held.
It has no approval as a production fallback.

Retain the [first C# waiter miss](../1b9c934e/#when-did-the-next-request-finish),
[Blood teardown issue](https://github.com/davidfowl/wirelab/issues/436)
and the [local Vigil timeout](https://github.com/davidfowl/wirelab/issues/10#issuecomment-8241880906).
The [release decisions](../../../docs/READINESS.md#production-exit-criteria)
still require candidate-specific review. No sustained qualification
or deployment took place.
