[Release criteria](../../../docs/READINESS.md#production-exit-criteria) · [Previous candidate](../b9923a21/)

# Server RC11

**Built twice, with identical files. No release decision has been made on it.**
The commit is [d994cb7ca370ceeabe4c288828105b030e11af51](https://github.com/davidfowl/wirelab/tree/d994cb7ca370ceeabe4c288828105b030e11af51).
RC10 stands at 4 of 7 decisions. None of them carries over, because the
C# library changed.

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

## What is still needed?

All seven [decisions](../../../docs/READINESS.md#production-exit-criteria),
on these files:

- a strict run, with all three parts passing in one attempt
- the HTTP, proof and interoperability checks that RC10 passed
- resources, including the allocation RC10 needed an exception for
- load from a separate host ([#9](https://github.com/davidfowl/wirelab/issues/9))
- promotion and rollback with an approved fallback ([#10](https://github.com/davidfowl/wirelab/issues/10))
- an uninterrupted clean run and an independent review ([#11](https://github.com/davidfowl/wirelab/issues/11))

GitHub keeps the archives for 30 days, until 31 January 2027.
