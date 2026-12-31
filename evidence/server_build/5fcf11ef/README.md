[Release gates](../../../docs/READINESS.md#production-exit-criteria) · [Previous candidate](../97696b55/)

# Server RC9

**Hold.** The source is [5fcf11ef45df59f7a0766c916a72c66eeee419c3](https://github.com/davidfowl/wirelab/tree/5fcf11ef45df59f7a0766c916a72c66eeee419c3).
On 31 December 2026 we requested [strict verification](https://github.com/davidfowl/wirelab/actions/runs/52943983785)
and [paired builds](https://github.com/davidfowl/wirelab/actions/runs/52943983811)
on that revision. [All three parts failed](#why-did-the-blood-proof-check-stop).
The two scoped C# passes stand. The failed suite rules out this release.

## Why did the Blood proof check stop?

[Part 1](https://github.com/davidfowl/wirelab/actions/runs/52943983785/job/163938437924),
[part 2](https://github.com/davidfowl/wirelab/actions/runs/52943983785/job/163938438310)
and [part 3](https://github.com/davidfowl/wirelab/actions/runs/52943983785/job/163938438180)
passed the hosted duplex cases and then rejected the producer branch
before invoking Lean. All three [receipts](archives.csv) matched the expected
revision, script and compiler. Codex reviewer `review24` reproduced
the failure independently on the local export. The previous observer
expected the decision to be negated immediately. The [caller changed](https://github.com/davidfowl/wirelab/commit/fcf922e4)
to save it during partial write accounting.

The [updated observer](../../../tests/server/duplex/) checked the saved
decision, both reloads, cancellation and the deadline. Lean passed the
same 11-block decision. On private loopback the existing altered build
still ended a reply prematurely for both fixed and chunked uploads.
These local results apply to the revised check. RC9 stays rejected.

## Why change candidates?

[RC8 failed strict verification](../97696b55/#why-did-part-1-stop).
The revised rustc test observer names the specific test and fails on
unrecognized output. Both tests passed locally. Preserve the unexplained
failure. No server timeout or pass threshold was changed to address it.

The first release target remains the C# .NET 11 JIT [private origin](../../../bench/soak/origin/#private-origin-contract)
behind nginx 1.31.12. Use the same [budgets](../../../bench/soak/origin/#release-limits)
on four vCPUs with 512 MiB, no swap, 64 slots, a 96 MiB managed heap
and 32 MiB of upload credit. **Two of seven C#
decisions have passed.** HTTP behavior and [interoperability](interop/)
meet the private contract. Six requests that needed a trailer failed
through nginx. Applications on this route must put required data in
the body.

| Server | Relevant changes since RC8 | Release decision |
|---|---|---|
| C# | Library and load application sources match. Native AOT has additional checks. | Hold for proof review, resources, sustained performance, operations and release review. |
| Blood | [Opt-in Linux abort](https://github.com/davidfowl/wirelab/commit/fcf922e4) and teardown tests changed. | Hold for [#436](https://github.com/davidfowl/wirelab/issues/436) and separate qualification. |
| Native Rattle | Library sources match. [The load application](https://github.com/davidfowl/wirelab/commit/b241af3c) changed how downloads wait. | Hold for memory and progress at the declared worker count. The rustc checks give no native verdict. |

Keep the [resource misses](../97696b55/resources/level/), [queue and
scheduling misses](../97696b55/resources/observed/) and [rollout misses](../97696b55/rollout/)
visible. Do the next sustained measurement with the [separate driver](../../../bench/soak/origin/split/).
RC6 remains a rehearsal partner. There is no approved fallback.

## What is good enough for the first C# release?

Qualify [Probe.dll](load/dotnet.json) using [Http11.dll](dotnet.json)
on Linux x86-64 with the [pinned SDK 11.0.101](https://github.com/davidfowl/wirelab/blob/5fcf11ef/scripts/setup-dotnet.sh)
and .NET 11.0.1 JIT. The [application](https://github.com/davidfowl/wirelab/blob/5fcf11ef/bench/soak/csharp/Program.cs)
calls `HttpServer.ListenGracefullyAsync`. Only nginx may send application
traffic to the origin. Its [two workers](https://github.com/davidfowl/wirelab/blob/5fcf11ef/bench/soak/origin/paced.conf.in)
share 56 places. Leave eight origin slots for headroom. Disable upstream
reuse and retries and cap the body at 4 MiB. Keep the existing .NET thread pool.
The [earlier recovery miss](../97696b55/resources/level/) still counts
against a release until the isolated test establishes recovery.

| Decision | RC9 evidence and remaining work |
|---|---|
| HTTP behavior · pass | [Both builds](#what-passed-on-the-archived-servers) meet the private profile with two documented RFC departures. |
| Proof coverage · hold | [Independent scope review](https://github.com/davidfowl/wirelab/issues/7#issuecomment-8251969403) accepts selected compiled paths. The [owners reconciled the two case records](https://github.com/davidfowl/wirelab/commit/27950ea4) after the freeze. Reader obligations remain open. |
| Interoperability · pass | [The proxy matrix](interop/) supports body data. Do not depend on request trailers. |
| Resources · hold | [Short admission checks](review/) cannot establish recovery at 64 slots. Check all queues, threads, memory and sockets on the isolated origin. |
| Sustained service · hold | Run three fresh starts at 100 and 200 offers/s and observe stress at 400/s using the [separate driver with proxy accounting](../../../bench/soak/origin/split/). |
| Operations · hold | [Restart and both directions of a swap](restart/) passed short checks. Repeat under sustained traffic with an approved fallback. |
| Reproducibility · hold | [Builds repeat](rebuild/). Require the full uninterrupted clean run and final independent review. |

## What passed on the archived servers?

[C# job](https://github.com/davidfowl/wirelab/actions/runs/52943983811/job/163916923458) · [Blood job](https://github.com/davidfowl/wirelab/actions/runs/52943983811/job/163916923124) · [ZIP hashes](archives.csv)

| Check | C# .NET 11 JIT | Blood | Native Rattle |
|---|---:|---:|---:|
| Schedules per build, two builds each | [3,908](dotnet.json) | [3,908](blood.json) | [3,908](rattle.json) |
| RFC requests / switch requests / duplex pass lines per build | [113 / 13 / 30](contracts/dotnet.json) | [113 / 13 / 30](contracts/blood.json) | [113 / 13 / 51](contracts/rattle.json) |
| Shared upload limit stages, first build | [9](limits/dotnet.json) | [9](limits/blood.json) | [9](limits/rattle.json) |
| Requests through nginx per load build | [21/21](load/dotnet.json) | [21/21](load/blood.json) | [21/21](load/rattle.json) |
| Waiting GET from dial, left | [291.36 ms](profile/dotnet-left.json) | [254.89 ms](profile/blood-left.json) | [253.96 ms](profile/rattle-left.json) |
| Waiting GET from dial, longer right | [293.60 ms](profile/dotnet-longer-right.json) | [252.77 ms](profile/blood-longer-right.json) | [252.26 ms](profile/rattle-longer-right.json) |

**Pass [#6](https://github.com/davidfowl/wirelab/issues/6) for the private C# origin.**
Each build ran 374 server schedules, 48 request body schedules and
3,486 handoffs. In separate checks on both copies, the frozen RFC driver
rejected 18 deliberately altered replies. The duplex counts include
summary lines. The two [RFC exceptions](../1b9c934e/#which-requests-can-this-origin-accept)
for chunk extensions and empty transfer coding list members still apply.
This leaves the broader client and public-server issue open.

Codex reviewer `review24` independently matched the three C# ZIPs to
GitHub, checked 44 kit checksum entries, eight library copies, 12 load
outputs and both server reports, and reconciled the local results
offline. We separately ran [Lean](writer.json) on the archived
`Http11.dll` used by the load application. EOFIL, HeadEOF and WriterIL
passed for the [specific paths they cover](../#which-library-did-lean-check).
The runtime, full reader and writer and independent proof review remain
outside that result.

Use the [archive procedure](../97696b55/results.md) with the RC9 revision,
these records and [nginx 1.31.12](interop/SHA256SUMS). We ran
[contracts](../97696b55/contracts.py) on CPUs 0–1 and the [route and
64-slot waiter](../97696b55/profile.py) on CPUs 3–4 in separate loopback
namespaces. C# and Blood used harness `cfec4c75`. Rattle used
`d532a6ef` with the same drivers. All six builds returned 32 MiB
of credit and drained. Retain the earlier [1,431 ms
miss](../../../bench/soak/origin/slots/). A short check on shared
hardware cannot qualify a sustained run.

The [fresh rebuild](rebuild/) matched all 78 file copies across the three
languages and repeated all 18 direct pairings.
A second reviewer [ran 42 admission and pressure schedules](review/)
on all three original kits. All 42 reproduced the hosted results.

## What happened during a process failure?

On the first copy of each [archived adapter](outcomes/rc9.trace),
C# passed 68 exchange schedules, Blood 76 and native Rattle 159.
[Vigil](../../../spec/vigil/native_listeners.vigil) accepted all nine
listener marks for failed binding, drain and expiry. All three modeled
mistakes were detected. [Replay](../#how-can-i-check-the-outcome-counters)
checks listener accounting. It gives no timing guarantee.

The [C# operations checks](restart/) distinguished local and upstream
refusals, preserved a pending upload across a failed bind and observed
one 502 after forced loss. A replacement served the next POST.
Swaps between RC6 and RC9 checked 112 uploads in each direction.
Keep operations open for an approved fallback and sustained rollout.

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
