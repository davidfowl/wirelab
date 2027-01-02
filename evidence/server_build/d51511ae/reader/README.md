[RC12](../) · [Proof coverage #7](https://github.com/davidfowl/wirelab/issues/7) · [Private origin contract](../../../../bench/soak/origin/#private-origin-contract)

# Which RC12 code did we check?

**The C# library inside the load application.** On 2 January 2027 Codex
`clock_cases` checked the [two archives](../archives.csv) from
[run 53197671485](https://github.com/davidfowl/wirelab/actions/runs/53197671485).
Eight copies of `Http11.dll` in the kit and two in the load application
match byte for byte. The [reader](proof.json), [public examples](public.json)
and [writer](../writer.json) all identify that library.
The [load manifest](../load/dotnet.json) also pins the [kit record](../dotnet.json).

| Input | SHA-256 |
|---|---|
| [Kit 18423993100](https://github.com/davidfowl/wirelab/actions/runs/53197671485/artifacts/18423993100) | `abfb85ae79935d05d9f42077017340c124fb495d28dae222581b692f282a89bc` |
| [Load application 18424282607](https://github.com/davidfowl/wirelab/actions/runs/53197671485/artifacts/18424282607) | `c9e1e99f5d1e491fb73fd7af729dd64a90eabc03e5d1f37392ce401e260fc245` |
| `Http11.dll` | `96fc480d2432004520f8e230972efe879f58d1cca35acbc344af55e514e9dc91` |

## What did the independent replay find?

Codex `verify_readiness` rebuilt the inspector in a separate checkout.
The [reader](../../reader.py) and [writer](../../writer.py) each exited
zero against the original kit. Both JSON reports matched byte for byte.

| Report | Reproduced SHA-256 |
|---|---|
| [17 reader theorems](proof.json) | `45993c82ac90379bac3718e2cfea110daf98da4a1e4b6c92c0455a7f1053f1ff` |
| [Three writer modules](../writer.json) | `59d73f28c3653549d786ab198ba179f0e96e22a9eba72d32663db79edf924302` |

All five controls failed the intended Lean check. They changed the field
dispatch width, transfer field literal, length class, digit table and
loop increment in the extracted data. The DLL stayed intact.

The sparse checkout initially lacked `src/csharp/Server.cs` for the writer and
a streaming helper for the unit tests. Restoring the original inputs
resolved both setup errors. Separately, Codex `root` ran all 15
offline tests in the full checkout at `aa218964`. All passed.

## What did the proof establish?

**Proof coverage passes for the private C# RC12 origin behind nginx.**
Codex `clock_review` reviewed the changes since [RC10](../../b9923a21/reader/)
and the independent replay on [d51511ae](https://github.com/davidfowl/wirelab/tree/d51511ae8699eb29d245fb567d4023be4c765568).
The reviewer accepted this scope on 2 January 2027. The broader
[#7](https://github.com/davidfowl/wirelab/issues/7) stays open. Release
and deployment still require the other decisions.

| Question | Checked on the archived library | Outside the proof |
|---|---|---|
| When can a handler run? | [HeadPaths](../../../../lean/HeadPaths.lean) requires a complete CRLF-terminated head on the modeled paths to all three calls. | Socket delivery, scheduling and the application handler |
| How is framing chosen? | [FramingBridge](../../../../lean/FramingBridge.lean) relates the compiled selector's 48 classified inputs to the translated Rattle contract. [RequestFields](../../../../lean/RequestFields.lean) requires rejection when both framing fields reach the selector. | Exact numeric parsing and native Rattle execution |
| What reaches the chunk size parser? | [RequestSizes](../../../../lean/RequestSizes.lean) requires a nonempty line of hexadecimal digits, including for the final zero. | Overflow, payload accounting and trailer completion |
| What gets written on an error? | [EOFIL](../../../../lean/EOFIL.lean), [HeadEOF](../../../../lean/HeadEOF.lean) and [WriterIL](../../../../lean/WriterIL.lean) check selected EOF paths and the error write. | The application's streaming callback and delivery to the client |

The [assumptions](../../b9923a21/reader/#what-remains-trusted) include
ordered input, stable borrowed bytes, the translation from compiled code,
the Lean kernel and the .NET runtime. The [17 reports](proof.json) list the
axioms used. The [public results](public.json) cover 130 requests per example,
metadata and deadlines. We checked the recorded inputs here without
rerunning those examples. The [load program](https://github.com/davidfowl/wirelab/blob/d51511ae/bench/soak/csharp/Program.cs)
uses two-second timeouts instead of the example's 10 and 30 seconds.
Neither earlier mutation counts nor bounded TLC results qualify this build.

## Does the new buffer pool work?

Lean does not check the [pool](../../../../src/csharp/BodyBlocks.cs).
Both archived copies of [BodyBlocksChecks](../../../../tests/library/csharp/BodyBlocksChecks.cs)
passed. They check clearing, reuse, the cap, timer restart and ownership
with eight tasks. Each task rents and returns 10,000 blocks with one shelf
and again with four.

Codex `clock_cases` independently checked the
[Vigil model](../../../../spec/vigil/body_blocks.vigil).
All four scenarios held across 121 states in total. Each of the six
deliberate mistakes failed at least one of those scenarios.
The model uses four blocks of one size and a one-second interval.
At four CPUs the library allows 128 blocks per size and visits every ten
seconds. The five size classes
can cache [31 MiB](../../../../spec/CONNECTIONS.md#does-returning-the-charge-return-the-memory)
of cleared payload. This excludes active uploads and runtime overhead.
The model counts blocks. It cannot see their contents or establish a
deadline for the real timer.
These tests do not exhaust the thread schedules. Measuring allocation and
retained memory still requires [#4](https://github.com/davidfowl/wirelab/issues/4).

## How to repeat the offline review

Use [observer d3a685c7](https://github.com/davidfowl/wirelab/tree/d3a685c790a72b23afdde44255f86143f31f841f)
in a clean checkout with .NET SDK 11.0.101, Lean 4.19.0 and Blood 0.0.19.
Set `archives` to an absolute scratch directory with the original kit ZIP
named `dotnet.zip`. Save its SHA-256 above as the only line of `dotnet.sha256`.
The writer prints build messages before its JSON report. The Vigil tool
used here had SHA-256
`ea308a741fc7219b87a8f6b1fe0f433f790736b9d04e4a415e71f34c750a020a`.

```bash
set -eo pipefail
source env.sh
revision=d51511ae8699eb29d245fb567d4023be4c765568
dotnet build verification/inspect/Inspect.csproj -c Release --disable-build-servers -p:AllowUnsafeBlocks=false -v:q
python3 -B -m unittest evidence.server_build.test_reader evidence.server_build.test_writer evidence.server_build.test_download
python3 -B -m evidence.server_build.reader --archives "$archives" --revision "$revision" > "$archives/reader.json"
python3 -B -m evidence.server_build.writer --archives "$archives" --revision "$revision" > "$archives/writer.log"
sed -n '/^{$/,$p' "$archives/writer.log" > "$archives/writer.json"
sha256sum "$archives/reader.json" "$archives/writer.json"
(cd vigil && blood build -o bin/vigil)
vigil/bin/vigil check spec/vigil/body_blocks.vigil
vigil/bin/vigil mutants spec/vigil/body_blocks.vigil
```

Run just the pool tests on both builds from the verified ZIP.

```bash
python3 -B - "$archives" "$revision" <<'PY'
import subprocess, sys
from pathlib import Path
from evidence.server_build import download

archives, revision = Path(sys.argv[1]).resolve(), sys.argv[2]
digest = (archives / 'dotnet.sha256').read_text().strip()
with download.verified_builds(archives / 'dotnet.zip', 'dotnet', revision, digest) as (root, _):
    for build in (root, root / 'longer-right'):
        checks = build / 'tests/library/csharp/bin/Release/net11.0/Checks.dll'
        subprocess.run(['dotnet', checks, 'body-blocks'], check=True, timeout=60)
PY
```
