[Server RC10](../) · [Coverage decision #7](https://github.com/davidfowl/wirelab/issues/7)

# Which reader did Lean check?

**The archived C# library.** The [receipt](proof.json) identifies the
same `Http11.dll` as the [two clean builds](../dotnet.json), [load
application](../resources/writer/measured.json) and [writer checks](../writer.json).
The [strict run](https://github.com/davidfowl/wirelab/actions/runs/52970586029/job/164039279365)
logged a different library, `948bacd3`, and used a standalone fixture for
the framing proof. We therefore extracted the inputs again from
`f0590cb2` in the verified kit. No server rebuild was involved.

| Question | Evidence on this library | Boundary |
|---|---|---|
| Can a handler run before a complete head? | [HeadPaths](../../../../lean/HeadPaths.lean) checks all modeled paths to the three handler calls. Each requires a request line, zero or more fields and the final empty line. Each line ends in CRLF. A witness reaches each call. | The model starts a request with ordered input. It assumes the reviewed translation and API behavior below. |
| Which framing result follows from the classified fields? | [Observed.selectorCorrect](../../../../tools/cil.py) evaluates the compiled selector for 48 combinations. [FramingBridge.agreement](../../../../lean/FramingBridge.lean) connects those results to the translated [Rattle contract](../../../../src/rattle/framing/src/lib.rt). | The inputs are four roles, four transfer classes and three length classes. No raw field names or values enter this proof. |

The extractor counted 1,057 instructions in `Wire.Session`, 1,046
reachable in one request. The [inspector](../../../../verification/inspect/Program.cs)
checked the static field reference in the selector. The kit has token
`0x040000C1` where the fixture had `0x04000019`. The 48 entries agreed.
The proof checks the actual reference, instructions and entries together.

On 31 December 2026 Codex `review24` independently reproduced
all ten theorem reports in a clean checkout of `b1d4529b` using
.NET SDK 11.0.101 and Lean 4.19.0. Both JSON receipts had SHA-256
`a9d0e0cbad773c7dcb9eaa1c9eb7b9a35ff670ad1003b7f11ee074c98662ee00`.
The reviewer checked all eight library copies and reran the four
reader controls.

## What remains trusted?

The [head proof](../../../HEAD-PATHS.md#what-do-we-assume) assumes that
`Wire.Fill` supplies bytes in order or reports EOF, that the other
reviewed calls take no input early and that the IL translation is faithful.
It trusts span operations, copies, search, awaits and .NET execution.
The [receipt](proof.json) records the Lean axioms for each theorem.
`HeadPaths.checked` and `Observed.selectorCorrect` use none. Other
theorems use some combination of propositional extensionality, choice
and quotient soundness. The Rattle input here is the translated
postcondition. Native executable checks apply only to Rattle.

**Keep #7 open.** As the [case owner](https://github.com/davidfowl/wirelab/issues/7#issuecomment-8254263500)
explains, classification of the two framing fields and the hexadecimal
check on every request chunk-size line have tests but no end-to-end
proof. The [public test records](../../../CVE-TESTS.md) and altered
builds cover related rules. The strict rebuild's test results do not
identify this library by hash. The [historical 86 surviving
mutations](../../../MUTATION.md#why-86-faults-survive) belong to earlier
experiments. Neither replay establishes prevention of an entire advisory.

## What do the timing models add?

Codex `driver24` reviewed the [part 1 receipt](../archives.csv),
`verify.log` lines 13103–13352. Before its later test failure, TLC
reported the following numbers of distinct states for the full models.

| Model | States | Limit of the claim |
|---|---:|---|
| [RequestEnd](../../../../tla/RequestEnd.tla) | 312 | Two or five units of body work after the head |
| [Reuse](../../../../tla/Reuse.tla) | 227 | One four-unit message on an ordered stream |
| [ReadPublication](../../../../tla/ReadPublication.tla) | 64 | One cancellation and a successor |
| [Admission](../../../../tla/Admission.tla) | 469 | Capacity four and costs two, three and two |
| [Pressure](../../../../tla/Pressure.tla) | 28 | Size four with a window of one |
| [Recovery](../../../../tla/Recovery.tla) | 120 | Two writers and two waiting clients |

Recovery assumes weak fairness of disconnect and service separately.
The others assume weak fairness of the combined work action. A
continuously enabled action must eventually run. No real scheduler
deadline follows. Removing the corresponding checks lets always-close,
overbooking, early release and lost credit survive in the models.
The [listener trace](../outcomes/rc10.trace) records three C# observations
from 68 schedules. The [restart](../restart/origin_restart.trace) and
[rollback](../rollback/dotnet.trace) traces constrain event order.
They cannot establish sustained service or durable application effects.

## Repeat on the kit

Use observer `b1d4529b` and the [pinned tools](../../../../docs/guide.md).
From [run 52970585990](https://github.com/davidfowl/wirelab/actions/runs/52970585990)
save artifact 18330429988 as `dotnet.zip` in a fresh directory. Use the
SHA-256 from the [candidate-dotnet.zip row](../archives.csv) for
`dotnet.sha256`. Set `archives` to that directory.

```sh
source env.sh
dotnet build verification/inspect -c Release --disable-build-servers
python3 -B -m unittest evidence.server_build.test_reader evidence.server_build.test_writer evidence.server_build.test_download
python3 -B -m evidence.server_build.reader --archives "$archives" \
  --revision b9923a213f3c5b19a75e137ca252a088fd195573
```

The [replay](../../reader.py) verifies both copies and their reports,
uses a fresh Lean directory and checks the library again after Lean.
The offline controls reject an unexpected download, changed assembly,
missing or duplicate theorem reports and an admitted proof.
