# Server checks at f6bc52f2

**All six builds passed 3,908 schedules each.** Within each language
the two builds produced byte-identical artifacts.

| Record | Outputs per build | Schedules passed |
| --- | --- | ---: |
| [C# .NET 11](dotnet.json) | 21 files including library copies, 15 distinct names | 2 × 3,908 |
| [Blood](blood.json) | Hello, library checks and store | 2 × 3,908 |
| [Native Rattle](rattle.json) | Three programs, each matching its separate verdict | 2 × 3,908 |

On 28 December 2026 we built each server twice on one Debian 13 x86-64
host. The [previous run](../README.md) predates changes to the response
queue, handoff APIs and C# chunk writer. This run also uses the updated
shutdown observer. We finished compilation before starting the socket
tests and ran one build at a time.

The records give the SHA-256 digests common to each pair. We checked for
shared files between builds and rechecked each program before and after
its turn. All three pairs used the [same schedules](../README.md#what-runs-in-each-build)
with the original limits. Handoffs account for 3,486 of the 3,908 schedules.
Pressure uses 128 slots on C# and eight on each native peer. No clients
or performance rankings are covered.

## Which proof reached a tested binary?

Lean 4.19.0 checked `EOFIL`, `HeadEOF` and `WriterIL` against the tested
`Http11.dll` with SHA-256
`5757c76e4e1b85a7d6720a959cff35a6aa540dc688409afe47002daf50d8b1d5`.
This [covers selected error paths](../../../verification/error_writer/).
It leaves the CLR, metadata extraction and shutdown timing outside the proof.
Blood's native code passed the socket suite. This run adds no proof about
its optimized machine code.

## What did the models check?

These are checks of the models at this revision. The socket runs use the
candidate binaries. The two results answer different questions.

- [TLC protocol checks](../../../tla/check.py) returned all 27 expected
  outcomes. The ordinary models visited 188 distinct states for reframing,
  372 for switching, 227 for reuse, 187 for two pipelined requests, and
  30 and 58 for the two Expect configurations. They assume weak fairness
  of the work action. Removing the content invariant let a swapped payload
  through. The full invariant caught it.
- [TLC worker checks](../../../tla/check-room.py) covered three connections,
  two workers and one send each. Safety explored 26,486 distinct states
  with a limit of two. Progress explored 14,005 with a limit of one and
  weak fairness for the keeper and each worker. Both safety controls and
  both progress controls failed as intended. Deadlock detection is off in
  these two configurations.
- [Vigil](../../../scripts/ci/vigil.sh) passed 69 tool tests and the project
  checks on archived traces. The first partial export omitted an input
  under `bench/`. The complete checkout passed. The traces describe
  earlier runs, so they provide no new observations of these binaries.

Run `python -B tla/check.py`, `python -B tla/check-room.py` and
`bash scripts/ci/vigil.sh` at the pin with the [project tools](../../../docs/guide.md#toolchains).

## Repeat on another host

Use a checkout at [f6bc52f2](https://github.com/davidfowl/wirelab/tree/f6bc52f296b26f72d5aed3e9e9e2e5a3407ba695)
and keep this record in a separate directory. Follow the
[build instructions](../README.md#run-it) with that full commit ID as
`pin`. In the loop use `cmp "$records/$lang.json" "$out/$lang.json"`
with `records` set to the path of this directory. Keep both records if
they differ. Run the .NET reader against the exact tested library.
Record the machine, compiler and linker versions, input caches and any
failures before comparing timings.

We used Python 3.12.14, SDK 11.0.101 with the [six package hashes](../../dotnet_build/result.json),
Blood 0.0.19 with Clang and LLD 19.1.7, and native Rattle at `3237c149`.
The Rattle command in those instructions asks Bazel for a full build.
For these local results we queried Bazel 9.3.1 in each archived tree,
checked the [action graph](../../check-rattle-plan.py) and required
`checks/handshake.rs` and `checks/handler.rs` in the inputs of the
`handler_checks` theorem. We ran the generated interface, body, contract,
theorem and typing commands for all nine local dependencies and
`http11`. We then ran the body, theorem, verdict and publish commands
for each executable. The native compiler, standard library and checked
logic came from the local toolchain cache. No Rust fallback was used.

## What remains for [#11](https://github.com/davidfowl/wirelab/issues/11)?

Rebuild on another machine without the development cache, compare against
these records, then run the full verification suite and independent release
review on that candidate. [GitHub's fast run](https://github.com/davidfowl/wirelab/actions/runs/52325682353)
selected C# only among the servers and did not compare digests.
The local runs do not resolve the [open release criteria](../../../docs/READINESS.md#production-exit-criteria),
including sustained load, Blood admission under pressure and the separate
security review.
