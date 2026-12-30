[Release builds](../) / [Candidate checks #461](https://github.com/davidfowl/wirelab/issues/461)

# Server RC4

**Hold release.** [b0365fd0](https://github.com/davidfowl/wirelab/tree/b0365fd051553415589b684d309304e088642a87)
targets C# on .NET 11, Blood and native Rattle on Linux x86-64. Two parts of the
[whole verification](https://github.com/davidfowl/wirelab/actions/runs/52710394561)
stopped on a missing prerequisite. The paired builds and the
[automatic fallback rehearsal](rollback/) answer separate questions.

## Where did strict verification stop?

[Parts 1](https://github.com/davidfowl/wirelab/actions/runs/52710394561/job/163130924991)
and [2](https://github.com/davidfowl/wirelab/actions/runs/52710394561/job/163130925541)
checked out `b0365fd0` with `KEEP_GOING=false`. Both exited 127 at
[line 228](https://github.com/davidfowl/wirelab/blob/b0365fd0/verify.sh#L228)
before comparing Blood's policy with Lean. All three machines needed
`src/blood/wire`. Only part 3 included the
[install step](https://github.com/davidfowl/wirelab/blob/b0365fd0/verify.sh#L173).

[Part 3](https://github.com/davidfowl/wirelab/actions/runs/52710394561/job/163130925576)
was still running when this hold was recorded. The Rattle compiler
SHA-256 in both completed jobs was
`f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0`.

The [splitter fix](https://github.com/davidfowl/wirelab/commit/bb76389799191d5c7aadd968e658eead2cc1c169)
keeps installation on each machine. The regression failed on the old
parts 1 and 2. In three fresh directories, the corrected install and
policy commands built six identical binaries and all 48 answers matched
Lean on each installation. Require one complete strict run on a corrected
revision. The [successor run](https://github.com/davidfowl/wirelab/actions/runs/52722899160)
is separate from this decision.

## Did both builds produce the same programs?

[GitHub Actions](https://github.com/davidfowl/wirelab/actions/runs/52714612035)
ran the workflow from `cc62f39d` on 30 December 2026. It built the
requested source revision `b0365fd051553415589b684d309304e088642a87`.
Each language had two fresh directories on one runner with shared tools.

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
