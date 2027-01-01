[Release criteria](../../../docs/READINESS.md#production-exit-criteria) · [Previous candidate](../b9923a21/)

# Server RC11

**C# private origin: 2 of 7 decisions pass.** They are HTTP behavior and
interoperability. Two clean runs built identical files.
The commit is [d994cb7ca370ceeabe4c288828105b030e11af51](https://github.com/davidfowl/wirelab/tree/d994cb7ca370ceeabe4c288828105b030e11af51).
RC10 stands at 4 of 7 decisions. None of them carries over, because the
C# library changed. We ran two of the checks again.

[First build](https://github.com/davidfowl/wirelab/actions/runs/53165743018) · [Second build](https://github.com/davidfowl/wirelab/actions/runs/53165744871) · [Whole verification, listing every failure](https://github.com/davidfowl/wirelab/actions/runs/53134554587)

## What changed since RC10?

| Server | Change |
|---|---|
| C# | A forwarded reply that the client stopped reading now [ends with a reset](https://github.com/davidfowl/wirelab/commit/2d3b4e56). A connection gets its [full 100 ms](https://github.com/davidfowl/wirelab/commit/81a1f82b) before it may be told that a reply is its last. |
| Blood | The same [reset for forwarded replies](https://github.com/davidfowl/wirelab/commit/2d3b4e56). Every host now [says how an abandoned reply ends](https://github.com/davidfowl/wirelab/commit/bec336e1). |
| Rattle | A reply that went out whole but late [keeps the ordinary close](https://github.com/davidfowl/wirelab/commit/fb565d2a). |

Two tests changed as well. One [waits for its clients](https://github.com/davidfowl/wirelab/commit/446b0c57)
before it stops the listener, which is where RC10's strict part 1 failed.
The other [catches a server that keeps quiet clients](https://github.com/davidfowl/wirelab/commit/7c63b062)
on a loaded machine too. The conformance suite is the same as RC10's.

## Did both builds agree?

**Yes.** All 78 copies of the kit and load files have the same bytes in
both runs. They were built in two source trees in each run, on separate
machines. We downloaded all 20 archives, and each matched the SHA-256 that
GitHub gives for it ([first](archives.csv), [second](rebuild/archives.csv)).
The reports differ only in timings and memory samples.

| Files checked | Same bytes in both runs | Same bytes as RC10 |
|---|---:|---:|
| [C#](dotnet.json) and [load app](load/dotnet.json) | 54/54 | 18/54 |
| [Blood](blood.json) and [load app](load/blood.json) | 8/8 | 0/8 |
| [Native Rattle](rattle.json) and [load app](load/rattle.json) | 16/16 | 0/16 |

## What passed?

- **The server suite.** 3,908 schedules on each of the 12 copies.
- **The pairs.** All [18 direct runs](pairs.json) in each build, every
  client with every server on both copies.
- **Shared upload limits.** [C#](limits/dotnet.json), [Blood](limits/blood.json)
  and [Rattle](limits/rattle.json), in both runs.
- **The compiled C# writer.** Lean checked EOFIL, HeadEOF and WriterIL on
  the built library, with the [existing limitations](../#which-library-did-lean-check).
- **The whole verification.** Every command passed on this commit, in three
  parts on three machines. That run goes on after a failure and lists them
  all, so it does not count as the strict run.

## Does the C# origin behave correctly behind nginx?

**Yes, on every check RC10 passed.** We ran RC8's drivers unchanged on the
downloaded files, on private loopback on 1 January 2027.

| Check | Result |
|---|---|
| [RFC, switch and duplex checks](contracts/dotnet.json) | 113 requests, 13 switch requests and 30 duplex lines on each copy. The output is the same as RC10's, line for line. |
| Requests through nginx | 21/21 on each copy ([first](profile/dotnet-left.json), [second](profile/dotnet-longer-right.json)) |
| Waiting behind 64 full slots | Answered 270 ms and 269 ms after dialing, including the 250 ms hold |
| [Who sent the 503?](outcomes/refusals-dotnet.json) | nginx when it was full, with no overload counted at the origin. The origin when its upload credit ran out, with one. |

The [RFC audit](../../RFC9112.md) carries over, because the conformance files
are the same as RC10's. These checks ran on one machine. They say nothing
about the slowest replies under load.

## Do Blood and Rattle behave the same way?

**Yes, on every check they passed in RC8 and RC9.** We ran the same drivers
on both archived copies of each on 1 January 2027.

| Check | Blood | Native Rattle |
|---|---|---|
| RFC requests, switch requests and duplex lines per copy | [113, 13 and 30](contracts/blood.json) | [113, 13 and 51](contracts/rattle.json) |
| Output compared with [RC9](../5fcf11ef/contracts/) | The same | The same |
| Requests through nginx | 21/21 on [each](profile/blood-left.json) [copy](profile/blood-longer-right.json) | 21/21 on [each](profile/rattle-left.json) [copy](profile/rattle-longer-right.json) |
| Waiting behind 64 full slots, from dial with the 250 ms hold | 253 ms | 252 ms |
| Who sent the 503? | [Told apart](outcomes/refusals-blood.json) | [Told apart](outcomes/refusals-rattle.json) |
| RC10 to RC11 with 55 uploads in flight | [Passed](forward/blood.json) | [Passed](forward/rattle.json) |
| RC11 back to RC10 | [Passed](rollback/blood.json) | [Passed](rollback/rattle.json) |
| One server at nginx's limit of 56 | [Passed](interop/edge/blood.json) | [Passed](interop/edge/rattle.json) |

**This is no release decision for either server.** Blood and Rattle need
their own, and the [route and limits](../../../bench/soak/origin/#release-limits)
so far are set for C#. Resources, sustained load and crash recovery have not
run for them on RC11.

## Can other clients and servers use it?

**Yes, with required data in the body.** Each result below equals RC10's.

| Check | Result |
|---|---|
| [Go and Node, direct](interop/direct.json) | 12/12 |
| [Go and Node through nginx](interop/nginx.json) | 6/12. nginx dropped the request trailer in all six chunked uploads. The [private route](../../../bench/soak/origin/#private-origin-contract) excludes applications that need one. |
| [Echo through nginx](interop/echo.json) | 9/9 pairs and 12/12 independent reads |
| [Seven stores](interop/SHA256SUMS) | 595 cases. The 139 lines match the recorded output except for Node's version. |

nginx 1.31.12 is the same file as RC10's, built again with the
[recipe in CI](https://github.com/davidfowl/wirelab/blob/d51511ae8699eb29d245fb567d4023be4c765568/.github/workflows/origin-recovery.yml). We built
Go and Kestrel as [documented](../819e2e5d/interop/BUILD.md), and their
hashes differ from RC10's. Node is 24.24.0, where RC10 used 24.22.3. A
first round with an nginx built on Ubuntu gave the same results. Nobody
else has repeated these checks yet. Use the [archive procedure](../97696b55/results.md#reproduce-the-archive-checks)
and the [comparison procedure](../1b9c934e/interop/#repeat-the-comparison)
with these [archives](archives.csv) and [inputs](interop/SHA256SUMS).

## Can a running server be replaced?

**Yes, between RC10 and RC11 in both directions.** On 1 January 2027 we ran
the [version change procedure](../#how-do-we-check-a-change-of-release) once
each way on private loopback. 55 uploads were held on the old server while
nginx switched to the new one and the old one was told to stop.

| Check | Result |
|---|---|
| [RC10 to RC11](forward/dotnet.json) | The old server finished its 55 uploads and stopped. The new one then held 56, which is the limit, and refused one more. All 112 checked replies were right. |
| [RC11 to RC10](rollback/dotnet.json) | The same |
| [A second server on the same port, then a killed one](restart/dotnet.json) | The second failed to start and the first kept its port. After the kill, the client got a 502, nginx did not send the POST again, and the replacement served the next one. |
| [One server at nginx's limit](interop/edge/dotnet.json) | 56 requests held, the next refused, and a replacement served once a slot was free |

Vigil accepts the order of events in [both](forward/dotnet.trace)
[changes](rollback/dotnet.trace) and in the [restart](restart/origin_restart.trace).
Moving the refill ahead of the drain breaks its rule in both directions.

**It also holds under steady traffic.** In a [12-minute run](rollout/) at
200 requests a second from RC10 to RC11 and back, all 144,000 requests
completed. Killing the controller halfway [lost no reply](rollout/#what-if-the-controller-dies-during-a-change)
either. All of this ran on one machine at a time, and the operations
decision stays open.

## Do the reader proofs hold for this library?

**Yes, and the decision waits for an independent reviewer.** We ran
RC10's [replay](../b9923a21/reader/#repeat-on-the-kit) on the archived
`Http11.dll`, which the load app shares.

- **The proofs.** Lean checked [17 theorems](reader/proof.json) on the
  instructions read from this library. They rest on the same axioms as on
  RC10. They cover the complete head before a handler runs, the choice of
  body framing, Content-Length together with Transfer-Encoding, and every
  byte of a chunk size.
- **The public cases.** The [CVE, deadline and limit checks](reader/public.json)
  gave RC10's results on both copies.
- **What the proofs assume.** The [same list](../b9923a21/reader/#what-remains-trusted)
  as for RC10. Since then only `Application.cs`, `HttpResponseBody.cs` and
  `IdleSlots.cs` changed in the C# server, and the request reader is in
  none of them.

The [writer checks](writer.json) passed on the same library.

## What is still needed?

Five [decisions](../../../docs/READINESS.md#production-exit-criteria) on
these files, and a strict run:

- a strict run, with all three parts passing in one attempt
- an independent review of the proof coverage above
- resources: [every limit holds but one](resources/). At 100/s it allocates
  5.1% too much per reply, and the owner decides whether to accept that
- load from a separate host ([#9](https://github.com/davidfowl/wirelab/issues/9))
- operations: [changes to RC11 and back pass](#can-a-running-server-be-replaced). It
  needs an approved fallback and the real deployment tools ([#10](https://github.com/davidfowl/wirelab/issues/10))
- an uninterrupted clean run and an independent review ([#11](https://github.com/davidfowl/wirelab/issues/11))

GitHub keeps the archives for 30 days, until 31 January 2027.
