[Release builds](../) / [Candidate checks #461](https://github.com/davidfowl/wirelab/issues/461)

# Server RC4

**Hold release.** [b0365fd0](https://github.com/davidfowl/wirelab/tree/b0365fd051553415589b684d309304e088642a87)
targets C# on .NET 11, Blood and native Rattle on Linux x86-64. Two parts of the
[whole verification](https://github.com/davidfowl/wirelab/actions/runs/52710394561)
stopped on a missing prerequisite. Part 3 passed. The paired builds and the
[automatic fallback rehearsal](rollback/) answer separate questions.

## What can we carry forward?

**No gate is closed for this release.** The [seven decisions](../../../docs/READINESS.md#production-exit-criteria)
apply to one build in one deployment. These were build checks and
private loopback rehearsals. No deployment or rollback target has been
approved. [RC3](../36afed90/) remains on hold.

| Gate | Evidence on RC4 | What still prevents a pass |
|---|---|---|
| [HTTP behavior #6](https://github.com/davidfowl/wirelab/issues/6) | All [six builds](#did-both-builds-produce-the-same-programs) passed the server suite. The [date checks](#do-the-original-dates-reach-the-application) observed forwarding. | Decide whether to accept the [restricted input contract](#which-rfc-choices-matter-behind-nginx) for the actual application and proxy. |
| [Security and proofs #7](https://github.com/davidfowl/wirelab/issues/7) | [Compiled C# checks](#did-the-c-checks-cover-the-downloaded-assembly) cover selected paths. Rattle verdicts match the executables. | The owner still needs to review coverage, proof assumptions and remaining risks on the exact build. |
| [Interoperability #8](https://github.com/davidfowl/wirelab/issues/8) | [Nine direct pairs](#did-all-nine-pairs-reuse-their-connections) reused connections. | Run the reference matrix and the selected intermediary path. Trailer counts alone cannot establish field identity. |
| [Resources #4](https://github.com/davidfowl/wirelab/issues/4) | [Upload credit](limits/) recovered in all three adapters. [Busy clients](#did-clients-keep-their-original-connections-under-pressure) finished with four reconnects and a separate runner status of 1. | Require the [Rattle idle retirement fix](https://github.com/davidfowl/wirelab/issues/478) and measure queues and reclamation under sustained load. Blood still needs the [abandoned reply behavior](https://github.com/davidfowl/wirelab/issues/436). |
| [Sustained load #9](https://github.com/davidfowl/wirelab/issues/9) | No qualifying run. The [111 missed starts](../../../bench/soak/arrivals/) belong to older programs. | Set deployment budgets before the run. Measure demand, responses and recovery with a separate driver host. |
| [Operations #10](https://github.com/davidfowl/wirelab/issues/10) | [Automatic fallback](rollback/) stopped forwarding on all three examples. | Exercise drain, restart and rollback with the actual application, proxy configuration and an approved fallback. |
| [Review #11](https://github.com/davidfowl/wirelab/issues/11) | The independent archive check passed. [Strict verification](#where-did-strict-verification-stop) failed. | Require complete strict verification on the corrected revision before requesting fresh paired builds. Independent rebuild and release review remain open. |

Blood's [pinned network API](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/std/sys/net.blood#L115-L159)
offers an ordinary close and a write shutdown. [Write shutdown](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/std/os/net.blood#L1581-L1582)
preserves queued bytes. Codex reviewer `switch_audit` also checked
[upstream at a15c01c8](https://github.com/anomalyco/blood/blob/a15c01c8007120c8df2b58000f64b90cf819006a/std/sys/net.blood#L124-L186).
Neither API documents the reset needed by [the teardown rule](../../../spec/TEARDOWN.md#what-if-we-give-up-on-a-reply).
This is a source review. Keep the Blood case open until a safe operation
is available and the native check passes.

### Which inputs match the next verification run?

The [workflow revision](https://github.com/davidfowl/wirelab/tree/44490cc5f744b19229ee850c6cd1376ffeffcb10)
of the next run includes the install fix. Check the actual checkout
in each job before crediting that run. Codex `root` and reviewer
`rc4_pair_audit` independently compared the paths and contents selected
by the [builder](../check.py), including conformance files. All 218 C#,
262 Blood and 202 Rattle inputs matched. From the repository root run

```sh
python3 -B - <<'PY'
from evidence.server_build.check import NAMES, archive, inputs

rc4 = 'b0365fd051553415589b684d309304e088642a87'
next_build = '44490cc5f744b19229ee850c6cd1376ffeffcb10'
for language in NAMES:
    before = inputs(archive(language, rc4))
    after = inputs(archive(language, next_build))
    if not before or before != after:
        raise SystemExit(f'{language} inputs changed')
    print(language, len(before))
PY
```

The [C# build](../../../scripts/build-dotnet.sh) also takes the Git revision
as an argument and embeds it in each assembly. Compare fresh binary hashes
and Rattle verdicts even where every source file matched. Keep the 23,448
executions below attached to RC4.

## Where did strict verification stop?

[Parts 1](https://github.com/davidfowl/wirelab/actions/runs/52710394561/job/163130924991)
and [2](https://github.com/davidfowl/wirelab/actions/runs/52710394561/job/163130925541)
checked out `b0365fd0` with `KEEP_GOING=false`. Both exited 127 at
[line 228](https://github.com/davidfowl/wirelab/blob/b0365fd0/verify.sh#L228)
before comparing Blood's policy with Lean. All three machines needed
`src/blood/wire`. Only part 3 included the
[install step](https://github.com/davidfowl/wirelab/blob/b0365fd0/verify.sh#L173).

[Part 3](https://github.com/davidfowl/wirelab/actions/runs/52710394561/job/163130925576)
passed on 30 December 2026 with the same checkout and
`KEEP_GOING=false`. It matched all 48 policy decisions per implementation
to Lean and reached the final [ResponseFieldScan](../../../lean/ResponseFieldScan.lean)
check. This covers only its assigned commands. The commands after
line 228 on the other two machines remain unverified by this run.

The three log archives matched the GitHub Actions SHA-256 digests.
Each machine record identified `b0365fd051553415589b684d309304e088642a87`.
The Rattle compiler SHA-256 on all three was
`f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0`.

| Log archive | Artifact ID | ZIP SHA-256 |
|---|---:|---|
| verify-1-1 | 18228433386 | `c25ee886e2899fcceba318a07794a956a186c607f03ca6138e300d804d51b98a` |
| verify-2-1 | 18228490508 | `deac0cf8b6f4f638e612dc9e7c619e099c4258b4092e14dc6518a6567a27d2c1` |
| verify-3-1 | 18240630518 | `d008d31e243a5c8c94001ddbe2a776796b1407d4d9d302cc31502113df7615d8` |

The [splitter fix](https://github.com/davidfowl/wirelab/commit/bb76389799191d5c7aadd968e658eead2cc1c169)
keeps installation on each machine. The regression failed on the old
parts 1 and 2. In three fresh directories, the corrected install and
policy commands built six identical binaries and all 48 answers matched
Lean on each installation. Require one complete strict run on a corrected
revision.

**Next candidate.** Keep the [next verification run](https://github.com/davidfowl/wirelab/actions/runs/52722899160)
as separate evidence. As the [admission owner reported](https://github.com/davidfowl/wirelab/issues/461#issuecomment-8220437912),
both `b0365fd0` and `44490cc5` predate the fix for a
[silent close under pressure](https://github.com/davidfowl/wirelab/issues/478).
A green run on either revision would leave that defect open.
Wait for the native Rattle result and the merged fix, then pin a revision
that contains it. Require all three strict parts on that exact revision
before commissioning fresh paired builds. Keep RC3 and RC4 on hold.

## Did both builds produce the same programs?

[GitHub Actions](https://github.com/davidfowl/wirelab/actions/runs/52714612035)
ran the workflow from `cc62f39d` on 30 December 2026. It built the
requested source revision `b0365fd051553415589b684d309304e088642a87`.
Each language had two fresh directories on one runner with shared tools.

All three jobs used Ubuntu 24.04.5 LTS, runner image `20261129.29.1`.
Each ZIP includes its own `packages.txt`. The [workflow](https://github.com/davidfowl/wirelab/blob/cc62f39dd023600ee33f93435e985b941f456ca1/.github/workflows/release-build.yml)
set `DOTNET_PROCESSOR_COUNT=4` for the suite. These are the build tools for each job.

- [.NET SDK 11.0.101](https://github.com/davidfowl/wirelab/blob/cc62f39dd023600ee33f93435e985b941f456ca1/scripts/setup-dotnet.sh) with Microsoft.NETCore.App 11.0.1.
- [Blood 0.0.19](https://github.com/davidfowl/wirelab/blob/cc62f39dd023600ee33f93435e985b941f456ca1/scripts/ci/tools.sh) with Clang and LLD `1:19.1.1-1ubuntu1~24.04.2`. The [builder](../build.py) removes the compiler comment section before comparing binaries.
- [Rattle at 3237c149](https://github.com/davidfowl/wirelab/blob/cc62f39dd023600ee33f93435e985b941f456ca1/scripts/setup-rattle.sh) with Bazel 9.3.1. Both roots shared a Bazel output user root.

| Job | Files per build | Checksums across both builds including reports | Schedules per build | Record |
|---|---:|---:|---:|---|
| [C#](https://github.com/davidfowl/wirelab/actions/runs/52714612035/job/163144986239) | 21 | 44 | 3,908 | [dotnet.json](dotnet.json) |
| [Blood](https://github.com/davidfowl/wirelab/actions/runs/52714612035/job/163144986642) | 3 | 8 | 3,908 | [blood.json](blood.json) |
| [Native Rattle](https://github.com/davidfowl/wirelab/actions/runs/52714612035/job/163144986620) | 6 | 14 | 3,908 | [rattle.json](rattle.json) |

The [archive check](../download.py) compared both sets of files with
each record and validated each report against the candidate's kit.
Each report covers 374 profile schedules, 48 request bodies and 3,486
handoffs. Across six builds that is 23,448 executions of 3,908 schedules.
Each Rattle executable also matched its own verdict.
Codex reviewer `rc4_pair_audit` independently checked all three archives
offline. All three Blood binaries matched RC3. All three Rattle binaries
changed. Each C# DLL contains its own revision and its hash changed.
Using .NET's `PEReader` on the first builds, we matched names, signature
blobs and raw method bodies by method definition row. That covers 1,527 bodies
in Http11, 1,990 in Checks, 11 in Example and 16 in Store. Matching
method bytes alone cannot establish equivalent metadata or behavior.

| GitHub archive | Artifact ID | ZIP SHA-256 |
|---|---:|---|
| candidate-dotnet | 18224214820 | `7562edb1c06479c03a6e463e48419ae07230ac7b266d3b2d0f06a444766105f5` |
| candidate-blood | 18225183490 | `634f9bc77c32066f902e57e4e11d8fb1b1e816f4bc29119fc018b578f3f5038e` |
| candidate-rattle | 18227743982 | `cabd648d0b64c0ffe8f0399e48f7d6acc06139cb65efa3c1bffb8952925bc342` |

Use the [download procedure](../#what-should-a-reviewer-download)
with the full revision above. The ZIPs have 30-day retention.

## Did all nine pairs reuse their connections?

**Yes.** On 30 December 2026 the first C#, Blood and native Rattle
builds each ran as client and server on private Linux loopback.
[All 18 results](pairs.json) passed in one run. We used [harness
1c484216](https://github.com/davidfowl/wirelab/commit/1c484216f9620969aa85d809a72960f6bc88c877)
with two CPUs, .NET 11.0.1 and Python 3.12.14. The ZIPs came from
the paired build above. The [new workflow job](../#can-each-client-reuse-a-connection-to-each-server)
will run on future builds.

| Profile | Per pair | Across nine pairs |
|---|---|---|
| Echo | Four 262,171-byte uploads, then one GET on that connection | 36 exact echoes and 9 GETs |
| Trailers | Three uploads on separate connections, each followed by a GET on the same connection | 27 trailer counts and 27 GETs |

The echo client tried fixed and chunked bodies with and without
`Expect: 100-continue`. It checked the returned bytes and the final
`Hello World!` reply. The second profile sent zero, one and three
trailers. The handler reported the count and the next GET returned 204.
Codex reviewer `rc4_pair_audit` independently checked these expectations
in the candidate source.

The counts cannot show the names, values or order at the handler. The
clients were the archived library checks. These results leave standalone
client applications, proxies and the actual deployment path outside
the run. [Interoperability #8](https://github.com/davidfowl/wirelab/issues/8)
remains open.

## Did clients keep their original connections under pressure?

**140 of 144 did for all 41 requests.** Every original connection
carried a verified reply both before and after the new client's
connection attempt began. Four clients received a complete reply
announcing close, observed EOF and reconnected. No client repeated a
request. All 5,904 incumbent GETs and three new GETs received the
expected reply. [Results by server](busy.jsonl).

| Example | Original sockets with 41 replies | Original replies | Replacement replies | New client, ms | Incumbent p99, ms | Server CPU, ms | Peak RSS, KiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| C# | 126/128 | 5,185 | 63 | 7.039 | 61.264 | 856.9 | 42,500 |
| Blood | 7/8 | 296 | 32 | 12.049 | 3.088 | 45.2 | 2,752 |
| Native Rattle | 7/8 | 296 | 32 | 12.331 | 1.941 | 23.1 | 1,588 |

C# announced close on replies 10 and 9 on two different connections.
That left 31 and 32 requests for their replacements. Blood and Rattle
each announced close on reply 9. The waiter clock includes connection
setup through verification. Incumbent p99 covers send attempt to
verified reply, before any reconnect. Server CPU spans the workload.
Peak RSS includes startup. The loads differ by a factor of 16 in client
count. These times cannot rank the implementations.

On 30 December 2026 [harness dc6b79f8](https://github.com/davidfowl/wirelab/commit/dc6b79f82c9649bd788adbee1b3b8f212d293b7b)
ran the [whole-GET workload](../../../tests/server/admission/qualification/#which-socket-finished-the-work)
once per first archived example. The driver and server shared CPUs 0
and 1 on Linux loopback. These client observations cannot establish
the server's slot ownership or queue depth. Sustained progress remains
open under [#4](https://github.com/davidfowl/wirelab/issues/4).

**Runner status.** All three rows passed. The enclosing shell reported
exit 1 after printing the results. In the same execution environment
`set -e; exit 0` alone also reported 1. Without the explicit exit,
`set -e; true` succeeded. We kept the nonzero status and did not repeat
traffic. Codex reviewer `rc4_pair_audit` independently recomputed
the counts from the closing reply numbers.
Only the live check saw the per-request timestamps and response bytes.

## Did the first adapters return shared upload credit?

All three passed [nine shared upload checks each](limits/) on the
downloaded builds. Each returned all eight bytes and accepted another
upload. The resource gate still needs sustained evidence.

## Which RFC choices matter behind nginx?

**Keep #6 open.** Of the [eight server exceptions](../../RFC9112.md#requirements-on-a-server),
three rows describe two deliberate departures from a MUST. They limit
which senders the origin can support. The [proposed workload](../../../bench/soak/run.py)
uses one length or plain chunked encoding. Its success could never
resolve those compatibility decisions.

| RFC and rows | Origin behavior | Decision for the [small origin](../../../bench/soak/origin/) |
|---|---|---|
| 9112 §§2.2, 3 and 9110 §5.5 · 3 | Require CRLF, one space on either side of the target and no field value controls except tab. | Decline three optional tolerances. Keep the grammar. The paired kit includes [request-line spacing](../../../conformance/cases.json). |
| 9112 §6.3 · 1 | Reject repeated equal lengths. | Keep rejection. [9110 §8.6](https://www.rfc-editor.org/rfc/rfc9110#section-8.6) explicitly permits it. The inventory retains both rows. |
| 9112 §7.1.1 · 1 | Reject even well-formed chunk extensions. | Require uploads without extensions on the origin leg. This departs from the requirement to ignore unknown extensions. |
| 9110 §5.6.1.2 · 2 | Reject empty elements in `Transfer-Encoding`. | Require a single `chunked` token when this coding is used. Both the empty-element rule and the list grammar require more tolerance. See [framing](../../../spec/FRAMING.md#what-about-values-that-almost-parse). |
| 9112 §9.5 · 1 | A full listener can [retire an idle connection](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot) to make progress. | The [proxy configuration](../../../bench/soak/origin/capacity.conf.in) sends `Connection: close` upstream. It cannot exercise origin reuse. Retain the direct pressure results and reassess if upstream pooling is enabled. |
| 9110 §5.6.7 · 2 fixture rows | The application chooses whether to interpret request dates. | The [C#](../../../bench/soak/csharp/Program.cs), [Blood](../../../bench/soak/blood/main.blood) and [Rattle](../../../src/rattle/checks/soak.rs) load handlers ignore them. A handler that parses dates needs all three formats and the 50-year rule with a known clock. [Forwarding](#do-the-original-dates-reach-the-application) covers neither. |

Codex reviewers `switch_audit` and `rc4_pair_audit` checked the scope.
The inventory, cited library tests and load handler sources match
`b0365fd0` at [6b5f8d08](https://github.com/davidfowl/wirelab/tree/6b5f8d08df8543065807926dfc017c3fe8dceef5).
The nginx configuration came later. The 3,908 schedules per build do
not establish that every inventory test ran. Before approval, the
owner must accept the restricted input contract or require wider
compatibility. Check the actual application and intermediary together
on the selected release. No assumption here about how nginx translates
other downstream inputs.

## Do the original dates reach the application?

The public request API leaves the interpretation of conditional dates
to the handler. A forwarding handler makes the values observable at
another HTTP server. The [conditional_dates case](../../../tests/library/proxy.py)
in [847389fd](https://github.com/davidfowl/wirelab/commit/847389fd9b611dddc59b207b85245a643024aa3e)
uses one connection on each side. Five GETs carry different values for
`If-Modified-Since` and `If-Unmodified-Since`. Each field takes all
three spellings of the 1994 example and both [century boundary
values](../../../spec/VALIDATORS.md#a-second-changes-the-century).
The sixth GET must have neither field. Each gets a 200 and the body `ok`.

On 30 December 2026 the first archived Checks builds of C#, Blood and
native Rattle each passed once on private Linux loopback. All 30 field
values matched, including internal spaces. All three final GETs were
clear. We verified archive digests before extraction and file hashes
after the run. The existing plain request and repeated field cases
passed on each build too. These cases are separate from the paired
suite. The observer ignores field name case and surrounding whitespace.
In offline controls it rejected a missing internal space, a changed
second, a stale field and reversed values of a repeated field.

To repeat with the harness above, set `archives` to the absolute path
containing the three verified extractions named dotnet, blood and
rattle. Restore execute permission on the native programs. From the
harness checkout run

```sh
source env.sh
python3 -B tools/netns.py python3 -B - "$archives" <<'PY'
from contextlib import chdir
from pathlib import Path
import sys
from tests.library import proxy

assert __debug__
cases = [item for item in proxy.CASES
         if item[1] in (proxy.plain, proxy.order, proxy.conditional_dates)]
assert len(cases) == 3
for folder, name in (("dotnet", "csharp"), ("blood", "blood"), ("rattle", "rattle")):
    with chdir(Path(sys.argv[1]) / folder):
        for case in cases:
            failure = proxy.attempt(proxy.STREAMING[name], case)
            assert failure is None, failure
            print(name, case[0], "passed")
PY
```

To check the observer separately, change only what `origin.head()`
reports to `check_forwarded`. Collapse the two spaces after `Nov`
to one. The comparison must fail even though the date still looks
readable. Leave the sent request and expected fields unchanged.

This checks the combined server and forwarding path. The origin
replied unconditionally. The two date parsing rows in the [RFC
inventory](../../RFC9112.md) still rely on the fixture.

## Did the C# checks cover the downloaded assembly?

Yes. Lean 4.19.0 accepted `EOFIL`, `HeadEOF` and `WriterIL` for the
first build's `Http11.dll` in the Checks directory. Its SHA-256 was
`cbdf79142c7ac672d82447bf9e5dead644aca7a00487c0a611576cbb0983d4d4`.
The [reader](../../check-error-writer.py) checked the kit before and
after inspection. Only the metadata readers were built locally, with
SDK 11.0.101. The [proof](../../../verification/error_writer/) covers
selected compiled paths for premature EOF, the awaited error write and
the response bytes under the reader's interpretation. It assumes the
extraction and runtime semantics. It cannot establish delivery.

To reproduce, extract the verified C# ZIP, copy RC4's `conformance/`
directory beside its first report and set `kit` to the extraction root.
From the candidate checkout run

```sh
source env.sh
python3 -B evidence/check-error-writer.py --tested-kit "$kit" --record "$kit/dotnet.json"
```
