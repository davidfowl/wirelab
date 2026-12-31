[Server RC10](../) · [Coverage decision #7](https://github.com/davidfowl/wirelab/issues/7)

# Which reader did Lean check?

**The archived C# library.** The [receipt](proof.json) identifies the
same `Http11.dll` as the [two clean builds](../dotnet.json), [load
application](../resources/writer/measured.json) and [writer checks](../writer.json).
The [strict run](https://github.com/davidfowl/wirelab/actions/runs/52970586029/job/164039279365)
logged a different library, `948bacd3`, and used a standalone fixture for
the framing proof. We therefore extracted the inputs again from
`f0590cb2` in the verified kit. No server rebuild was involved.

## Independent decision

**Pass for C# RC10 behind nginx only.** The [contract](../../../../bench/soak/origin/#private-origin-contract)
limits the application to the private route. Treat request bytes as
untrusted. nginx terminates the external connection and sends one
request per upstream connection. Required data belongs in the body.
The risk reviewed here is that a reader could dispatch before agreeing
on the head or body boundary, or carry the wrong bytes into later work.
The decision concerns this [library and application](../resources/writer/measured.json),
the documented [trusted components](../../../TRUST.md) and the
limitations below. It grants no approval to deploy.

On 31 December 2026 Codex `independent_scope` reviewed observer
`32e72e0d`, RC10 source, the strict control logs and the case owner's
[open obligations](https://github.com/davidfowl/wirelab/issues/7#issuecomment-8254263500).
The reviewer endorsed this scope conditional on independent replay
and publication of these receipts and limits. Codex `review24`
rebuilt the inspector in a separate clean checkout and reproduced
all 17 theorem reports and five translation controls. The proof
receipts matched byte for byte with SHA-256
`3102030278751dbbaa0803141b5c95092501518321ffb9a8f26be86809d59200`.
[Both rerun examples](review.json) agreed with the [first run](public.json)
on all outcomes. Measured deadline timings differed by at most 0.12 s.
The reviewer recorded exit zero for each replay command. The enclosing
shell exited 1 afterward for an undetermined reason. A separate check
of checkout state and receipt digests passed.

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
the [original ten reports](https://github.com/davidfowl/wirelab/blob/e881e999/evidence/server_build/b9923a21/reader/proof.json) in a clean checkout of `b1d4529b` using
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

## Which two decisions now reach the compiled reader?

The [case review](https://github.com/davidfowl/wirelab/issues/7#issuecomment-8254263500)
identified two gaps between a tested rule and the earlier proof. Both
matter behind nginx. Closing the upstream connection after each reply
still leaves the origin responsible for deciding where its body ends.

**What if both Content-Length and Transfer-Encoding appear?** [RequestFields.conflict](../../../../lean/RequestFields.lean)
covers any order, number of fields and ASCII casing. If a request
containing both names reaches the framing selector, it selects
`Reject`. Earlier rejection is allowed. The [extractor](../../../../verification/request_fields.py)
checks the slice before the first colon, both name switches, projection
paths, presence stores and the inputs to the archived selector.
`Push` sets the transfer presence flag. With that flag set, none of
the compiled `Finish` branches can return `Absent`.

One reviewed assumption is that [Count](https://github.com/davidfowl/wirelab/blob/b9923a21/src/csharp/Server.cs#L492-L524)
either rejects or returns a nonnegative integer. Eight decimal digits
fit in a signed 32-bit integer. Longer inputs either reduce to at most
eight significant digits, return zero or throw. The argument trusts
the property accessors, ASCII comparisons and field-loop translation.
It establishes one implication. It leaves exact value parsing and
the eventual error response outside this theorem.

**Can a size line reach the numeric parser without every byte being
checked?** The [extractor](../../../../verification/request_sizes.py)
follows the request-mode store to the buffered pump on the same
`Wire`. It checks the branches from reading a size through the only
`Chunk` call in `PayloadAvailable`. The request branch checks bytes
from index zero in steps of one. `Chunk` throws on an empty span.
[RequestSizes.requestLine](../../../../lean/RequestSizes.lean) proves
that crossing these guards requires exactly a nonempty sequence of
hexadecimal bytes. Lean checks the runtime predicate on all 256 values
and the increment against the signed span limit.

This includes the terminal zero. The argument assumes the reviewed
[pump](https://github.com/davidfowl/wirelab/blob/b9923a21/src/csharp/Server.cs#L723-L743)
routes all sizes through that reader, the request flag stays set
and the borrowed bytes remain stable. Numeric overflow, payload
accounting and trailer completion need separate checks. Refusing all
extensions remains a [private policy](../../../../bench/soak/origin/#private-origin-contract)
that departs from RFC 9112 §7.1.1.

## Which historical cases reached this build?

The [public receipt](public.json) covers both copies of the archived
example and test adapter. They share the library with the revised load
application. The example exercises a different handler. For the
[24 tracked records](../../../CVE-MATRIX.md), use this breakdown for
the private origin only.

| Records | Archived C# evidence |
|---|---|
| 11 request rules | [Public suite](../../../../tests/library/cve_public.py) on each copy. 109 refusals, 21 served with a successor, then a fresh GET. These include 20 cases for CVE-2025-55315 and three for CVE-2026-88092. |
| 3 time limits | [Deadlines](../../../../tests/library/deadlines.py) checked idle, head and body expiry, steady upload progress and a fresh request. |
| 2 framing budgets | [Metadata](../../../../tests/library/chunk_metadata.py) checked buffered and streaming requests one byte below, at and one byte above the limit. |
| 2 range rules | This origin does not serve ranges. The example ignored all four Range fields. No claim about partial content. |
| 6 client or proxy rules | The selected application is an origin. Its decision excludes client and proxy roles and the behavior of nginx itself. |

Five controls change only proof inputs. A changed dispatch width,
shortened literal, wrong length class, missing digit and larger loop
step each fail the intended Lean check. Independently, the [strict
source rebuild](../archives.csv) caught all 17 C# controls in
`verify-1-1.zip`, `verify.log` lines 14479–14495. The three
[case-owner controls](https://github.com/davidfowl/wirelab/issues/7#issuecomment-8254263500)
had 11, 14 and two mismatches respectively. These are source controls
on RC10. No archived DLL was changed.

The deadline suite uses the example's 10 and 30 second defaults.
The [probe](https://github.com/davidfowl/wirelab/blob/65a22762/bench/soak/csharp/Program.cs#L7-L12)
sets two seconds. The suite checks the library policy. It cannot
guarantee timing on the target host. The [clock replay](../../../clock-proofs.log)
matched byte for byte including all five rejected changes.
Lines 4241–4245 of the same strict log show both metadata theorems
and both rejected changes. These seven controls exercise models.

Keep the [historical 86 survivors](../../../MUTATION.md#why-86-faults-survive)
with their original experiment. The [crosswalk](../../../CVE-TESTS.md)
and [case ledger](../../../CASES.md) still describe narrower properties.
Neither advisory establishes the cause from its wording alone. No
end-to-end prevention proof or comprehensive CVE coverage is claimed.
The [writer checks](../writer.json) cover selected EOF and error paths.
They do not cover the load application's response producer.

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

Use observer [32e72e0d](https://github.com/davidfowl/wirelab/tree/32e72e0d) and the [pinned tools](../../../../docs/guide.md).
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
python3 -B tools/netns.py python3 -B -m evidence.server_build.reader --public \
  --archives "$archives" --revision b9923a213f3c5b19a75e137ca252a088fd195573
python3 -B evidence/check-clock.py | diff -u evidence/clock-proofs.log -
```

The [replay](../../reader.py) verifies both copies and their reports,
uses a fresh Lean directory and checks the library again after Lean.
The offline controls reject an unexpected download, changed assembly,
missing or duplicate theorem reports and an admitted proof.
