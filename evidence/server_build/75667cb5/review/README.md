[Server RC2](../) / [Reproducibility](https://github.com/davidfowl/wirelab/issues/11) / [Review #446](https://github.com/davidfowl/wirelab/issues/446)

# Can we release server RC2?

**Hold.** On 30 December 2026 three Codex agents independently reviewed
the [candidate](https://github.com/davidfowl/wirelab/tree/75667cb571a8f8fa99d47833510e2714583e484d)
and [evidence at 81d0d77f](https://github.com/davidfowl/wirelab/tree/81d0d77f/evidence/server_build/75667cb5).
The server files matched, the schedule counts reconciled and all 42
selected schedules passed again. The clean-machine verification failed.

The [strict run](https://github.com/davidfowl/wirelab/actions/runs/52645763327/job/162918521245)
checked out RC2 with `keep_going=false`. It stopped at
[the listener simulation](https://github.com/davidfowl/wirelab/blob/75667cb5/tests/server/simulation/listener.py).
The scripted C# socket lacked `LingerState`, which the server uses when
abandoning a reply. That prevented compilation of the simulation. It
says nothing about how long a real shutdown took. The [later test fix](https://github.com/davidfowl/wirelab/commit/3b486b794adeeacebc182afb30db2eaf6c87e0f4)
belongs to a successor.

Keep RC2 frozen. Qualify a successor containing the test fix with one
uninterrupted clean `verify.sh native` run and review its own artifacts.
A diagnostic run that continues past failures cannot fill that gap.
The [RC1 shutdown miss](../#is-the-c-shutdown-miss-gone), deployment
limits, rollback and the [remaining release gates](../../../../docs/READINESS.md#production-exit-criteria)
remain open. Repeating these 42 schedules cannot settle them.

## What ran independently?

`rc2_reproduce` ran the original commands once on private loopback in a
fresh source tree, using hard links to the retained executables. All six
commands exited successfully with empty stderr. The [record](results.jsonl)
includes the arguments and every case result.

| Server | Admission | Pressure | Pressure slots |
|---|---:|---:|---:|
| .NET 11 | 4/4 | 10/10 | 128 |
| Blood | 4/4 | 10/10 | 8 |
| Native Rattle | 4/4 | 10/10 | 8 |

The admission cases cover overlap, a producer, its abort and release.
The pressure cases keep a small reply moving alongside a paused writer
and check recovery when writers resume or disconnect. They cannot
establish long-term queue fairness or a process memory bound. The
different slot limits also preclude a performance ranking.

To reproduce, extract `conformance`, `tools/netns.py` and `env.sh` from
the candidate into an empty directory beside the installed tools. Place
the 16 application files from the [three workflow archives](../interop/#inputs-and-scope)
at the paths in [SHA256SUMS](SHA256SUMS), restoring execute permission.
Run `source env.sh` and `export DOTNET_PROCESSOR_COUNT=2`. Before and
after, run `sha256sum -c "$review/SHA256SUMS"` with `review` pointing
to this directory. This also checks the seven kit inputs. Run each
recorded argument list prefixed with `python -B tools/netns.py`.
Keep `{port}` literal for the observer to expand. Compare each exit
code and the ordered JSON lines on stdout with its record.

`root` matched the six result sets to the original [suite report](../project.json).
Changing the C# slot count to eight, replacing a Rattle run with a
duplicate C# run, or removing one admission case each failed the offline
comparison. These controls check the evidence comparison.

## What did the original 59,613 passes cover?

`rc2_counts` checked the commands, ports, slot counts, case order and
20 report digests against the pinned [kit](https://github.com/davidfowl/wirelab/tree/75667cb5/conformance).
The reviewer enumerated the scripted inputs offline and reconciled each
row with the manifest and the report totals.

| Report section | Passed rows | Failed | Untested | Schedule executions |
|---|---:|---:|---:|---:|
| Profiles | 36 | 0 | 30 | 3,654 |
| Controlled reads | 6 | 0 | 6 | 6,951 |
| Scripted probes | 39 | 0 | 39 | 49,008 |
| Total | 81 | 0 | 75 | 59,613 |

Each full adapter passed 19,861 schedules. Each of the three direct
fixtures ran just ten client schedules. All 75 untested rows belong
to those fixtures. Check the actual probe and read rows when reviewing
the next candidate. `--require-all-for` requires the profiles alone.

The six server profiles account for 374 schedules per library. Add 48
request-body and 3,486 server-handoff schedules to get 3,908. The broad
report already includes those 11,724 executions across three libraries.
The six hosted roots repeated that coverage. Even within one run, some
inputs recur. The 3,486 handoff schedules contain 3,272 distinct
`(mode, width, data)` inputs.

## Which files do we trust?

`rc2_identity` checked all 60 conformance files against Git and all
24 archived server output paths against the [.NET](../dotnet.json),
[Blood](../blood.json) and [Rattle](../rattle.json) digests. The 18 .NET
paths include three copies each of the library DLL and PDB. They cover
14 of 15 digest keys. The standalone library's `Http11.deps.json` was
outside the upload. The three Blood and three Rattle programs matched.
The [proxy](../interop/) and [origin](../interop/origins/) runs separately
checked the native Rattle verdicts. The uploads omit those files.

`root` checked the three GitHub artifact digests against the recorded
ZIP digests for [the successful hosted run](https://github.com/davidfowl/wirelab/actions/runs/52603273178).
Each language pair shared a runner and toolchain. The
[workflow](https://github.com/davidfowl/wirelab/blob/75667cb5/.github/workflows/release-build.yml)
kept one root's applications and the comparison summary. It omitted the
other root's files and both detailed server reports. SDK and compiler
pins do not cover every host input. The .NET builds shared a restore
feed, Blood used the host linker and startup objects, and native Rattle
relied on Bazel and its locked dependencies.

These were separate agent reviews on shared infrastructure. They
establish consistency of retained files and reproduce the selected
behavior. They do not independently rebuild the compiler chain or
authenticate how the retained binaries were produced.
