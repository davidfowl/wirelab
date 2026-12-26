# Did Lean check the library that served the requests?

**Yes, for three specific checks on one .NET 11 build.** Both clean builds of
[5ff40eb](https://github.com/davidfowl/wirelab/tree/5ff40eb) produced the same
`Http11.dll`. Each copy passed the public server suite. The [compiled writer
check](../../verification/error_writer) then read the saved library directly.
The [record](result.json) identifies the compiler options by script digest,
the outputs by SHA-256 and the conformance inputs and schedule counts.

## Repeat the experiment

From the repository root with [the toolchains installed](../../docs/guide.md#toolchains),
Git, tar and Python 3, run the following in Bash. Keep the output directory for
the full reports. The script reads committed sources, ignoring local edits to
the server.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=2
out=$(mktemp -d)
python -B evidence/dotnet_build/check.py --servers --keep "$out/builds" \
  --revision 5ff40eb27eb866ed3b8ff040e0cd53c9644cb2f8 > "$out/result.json"
cmp evidence/dotnet_build/result.json "$out/result.json"
python -B evidence/check-error-writer.py --tested-kit "$out/builds/left" \
  --record "$out/result.json"
```

Omit `--revision` to test HEAD and keep its own record. The full commit ID
is in each assembly, so the comparison to the historical record applies only
to that revision. Without `--servers` the script checks build identity alone.

## What changed the bytes?

The [recipe](../../scripts/build-dotnet.sh) maps each source root to
`/_/wirelab`. It builds framework-dependent Release assemblies with the SDK
packs, no apphost and separate empty package directories. Each build starts
from a Git archive in a fresh directory with its own CLI home.

| Change | Result |
| --- | --- |
| Vary checkout paths with mapping disabled | All four DLLs and four portable PDBs differed. |
| Vary checkout paths with mapping enabled | All 21 files matched byte for byte. The record stores 15 names once and checks the three extra copies of the library and symbols. |
| Change one byte of the example greeting while holding revision metadata fixed | Only `Example.dll` and `Example.pdb` changed. |

A second full run reproduced the record. Reviewer `rebuild_check` independently
rebuilt the 21 files with the same SDK on this host and confirmed that changing
one byte in the store's copy of the library failed the comparison. The adapter
build emitted 14 distinct CS8632 nullable annotation warnings. Paths can explain
differences even with identical sources. The original [mixed shutdown
measurements](../../tests/server/shutdown/mixed_clock/BUILD-LOAD.md) lack the
artifacts needed to identify their cause.

## How far does the evidence reach?

Each matched build passed 374 schedules across six profiles, 48 streamed
request bodies and 3,486 server handoffs. The checker validates the adapter
commands, case identities, input hashes and counts. It checks the files before
and after the run. The proof command rechecks the files and local report before
and after reading the library. It builds only the metadata readers and Lean
dependencies. Use the ordinary checks to run the deliberately altered builds.

```bash
python -B -m unittest evidence.dotnet_build.test_check
python -B evidence/check-head-eof.py
python -B evidence/check-error-writer.py
```

The head check passed 312 fresh and pipelined request cuts on the direct
fixture. Together the two scripts rejected all ten separately altered builds.
These controls use fresh compilations, separate from the saved library.

The overlong-line filter had moved the compiled request-line read. The
[extractor](../../verification/head_path.py) still expected the old offset and
failed before Lean ran. It now checks the current exception regions and the
filter's type test and false branch. [HeadEOF](../../lean/HeadEOF.lean),
[EOFIL](../../lean/EOFIL.lean) and [WriterIL](../../lean/WriterIL.lean) passed
unchanged. They cover selected decisions about incomplete requests and error
responses. Metadata extraction, async resumption, the JIT and runtime remain
trusted.

This run used Linux x86-64, SDK 11.0.101, Microsoft.NETCore.App 11.0.1 and
Lean 4.19.0. The record assumes a trusted local runner and file system.
Cross-machine builds, the complete proof and interoperability suite on one
candidate and independent release review remain open in
[#11](https://github.com/davidfowl/wirelab/issues/11).
