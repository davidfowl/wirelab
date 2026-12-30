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

## Did the first adapters return shared upload credit?

All three passed [nine shared upload checks each](limits/) on the
downloaded builds. Each returned all eight bytes and accepted another
upload. The resource gate still needs sustained evidence.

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
