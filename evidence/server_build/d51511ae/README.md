[Release criteria](../../../docs/READINESS.md#production-exit-criteria) · [Previous candidate](../d994cb7c/)

# Server RC12

**Hold at 3 of 7 for the C# private origin behind nginx.** HTTP behavior,
[proof coverage](reader/) and interoperability passed. The commit is [d51511ae8699eb29d245fb567d4023be4c765568](https://github.com/davidfowl/wirelab/tree/d51511ae8699eb29d245fb567d4023be4c765568).
[New Azure measurements](resources/azure/) meet both allocation limits.
The 20-wave trial failed. David accepted the [resting memory behavior](resources/azure/#what-did-we-accept)
and moved further C# memory optimization to [#296](https://github.com/davidfowl/wirelab/issues/296).

[CI build](https://github.com/davidfowl/wirelab/actions/runs/53197671485)

## What changed since RC11?

**Only the C# server.** It [keeps cleared upload blocks for the next burst](https://github.com/davidfowl/wirelab/commit/d51511ae),
so a burst of uploads finds its memory instead of allocating it again. The
conformance suite is the same.

**Blood's and Rattle's files are RC11's, byte for byte**, [kits](archives.csv)
and load apps alike. What we [checked on them for RC11](../d994cb7c/#do-blood-and-rattle-behave-the-same-way)
is about these same files.

## Did independent builds agree?

**Yes.** CI built each server in two source trees.

| Files checked | Where they were built again | Same bytes |
|---|---|---:|
| [C#](dotnet.json) and [load app](load/dotnet.json) | In our container, two more trees | 54/54 |
| [Blood](blood.json) and [load app](load/blood.json) | RC11's two CI runs | 8/8 |
| [Native Rattle](rattle.json) and [load app](load/rattle.json) | RC11's two CI runs | 16/16 |

We downloaded all ten [archives](archives.csv), and each matched the SHA-256
that GitHub gives for it. Our C# build also passed the server suite. The
person who reviews the release still has to build it on their own.

## What passed in CI?

- **The server suite.** 3,908 schedules on each of the six copies.
- **The pairs.** All [18 direct runs](pairs.json), every client with every
  server on both copies.
- **Shared upload limits.** [C#](limits/dotnet.json), [Blood](limits/blood.json)
  and [Rattle](limits/rattle.json).
- **The compiled C# writer**, which we also [checked here](writer.json), with
  the [existing limitations](../#which-library-did-lean-check).

## Does the C# origin still behave correctly?

**Yes. Every result equals RC11's.** We ran the same drivers on the archived
files on 1 January 2027, on private loopback.

| Check | Result |
|---|---|
| [RFC, switch and duplex checks](contracts/dotnet.json) | The same output as RC11, line for line, on both copies |
| Requests through nginx | 21/21 on each copy ([first](profile/dotnet-left.json), [second](profile/dotnet-longer-right.json)) |
| Waiting behind 64 full slots | Answered 267 ms after dialing, including the 250 ms hold |
| [Who sent the 503?](outcomes/refusals-dotnet.json) | Told apart |
| [Go and Node, direct](interop/direct.json) | 12/12 |
| [Go and Node through nginx](interop/nginx.json) | 6/12. nginx dropped the request trailer in all six chunked uploads, as with RC10 and RC11. The [private route](../../../bench/soak/origin/#private-origin-contract) excludes applications that need one. |
| [Echo through nginx](interop/echo.json) | 9/9 pairs and 12/12 independent reads |
| [Seven stores](interop/SHA256SUMS) | 595 cases, with RC11's output |

nginx, Go, Kestrel and Node are the files and versions used for RC11.

## Can a running server be replaced?

**Yes, between RC11 and RC12 in both directions**, by the
[version change procedure](../#how-do-we-check-a-change-of-release).

| Check | Result |
|---|---|
| [RC11 to RC12](forward/dotnet.json) and [back](rollback/dotnet.json) | The old server finished its 55 uploads and stopped. The new one held 56 and refused one more. All 112 checked replies were right. |
| [A second server on the same port, then a killed one](restart/dotnet.json) | The first kept its port. After the kill, nginx did not send the POST again, and the replacement served the next one. |
| [One server at nginx's limit](interop/edge/dotnet.json) | 56 held, the next refused, and a replacement served once a slot was free |

Vigil accepts the order of events in [both](forward/dotnet.trace)
[changes](rollback/dotnet.trace) and the [restart](restart/origin_restart.trace).
The 12-minute change under steady traffic has not run for RC12.

## Do the reader proofs hold?

**Yes.** The [independent replay](reader/) reproduced all 17 reader theorem
reports and three writer module checks on the exact library in the load
application. Both archived builds passed the buffer pool tests. The
proofs cover selected HTTP decisions. Buffer ownership and cleanup have
separate tests and a bounded Vigil model.

## Will it meet the allocation limit?

**Yes at both measured rates.** After the [incomplete first trial](resources/),
the [four new Azure runs](resources/azure/) measured 31.14 KiB above payload
per checked reply at 100/s and 18.11 KiB at 200/s. A client waiting behind
64 occupied slots got its reply in 261 ms. The 20 upload waves recovered
within 46 ms each. A fall in the Linux peak estimate invalidated that
record. The quiet readings independently exceeded the growth limit.

Before the Azure trial we ran the load app from CI for
ten minutes at a time in our container, with the
[same traffic](../../../bench/soak/origin/proxied.py) and the
[same scoring](../../../bench/soak/origin/split/allocation.py).

| [KiB allocated above payload per reply](resources/local.json) | RC11 | RC12 | Limit |
|---|---:|---:|---:|
| 100 requests a second | 60.5 | **26.6 and 26.8** | 96 |
| 200 requests a second | not run | **15.1** | 48 |

**These numbers do not count toward the decision.** RC11 passes here with
60.5 and missed with 100.9 in CI, so this container is kinder than CI was. The
client, nginx and server also share four cores and have no cgroup limit here.
Of each run's 60,000 or 120,000 steady requests, 15 to 45 got a 503 while a
burst held the upload credit. The [limits](../../../bench/soak/origin/#release-limits)
allow 1%. None failed or was skipped. RC12's memory peaked at 157 to 161 MiB
against a limit of 176.

## What is still needed?

Four [decisions](../../../docs/READINESS.md#production-exit-criteria) remain.

- Review the [reported peak decrease](resources/azure/#what-failed-in-the-upload-waves)
  and decide whether the recorded evidence establishes the resource bounds.
  No reduction in C# resting memory is required for this decision.
- Measure load from a separate host ([#9](https://github.com/davidfowl/wirelab/issues/9)).
- Exercise the 12-minute change with an approved fallback and the intended
  deployment tools ([#10](https://github.com/davidfowl/wirelab/issues/10)).
- Pass all three parts of strict verification in one clean run and obtain
  independent review ([#11](https://github.com/davidfowl/wirelab/issues/11)).

GitHub keeps the archives for 30 days, until 31 January 2027.
