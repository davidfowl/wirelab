[RC9](../) · [Rebuild archives](archives.csv) · [Independent execution](../review/)

# Did the program bytes reproduce on fresh machines?

All **78 file copies** matched across the [first build](https://github.com/davidfowl/wirelab/actions/runs/52943983811)
and the [fresh rebuild](https://github.com/davidfowl/wirelab/actions/runs/52945369184).
Both used source `5fcf11ef45df59f7a0766c916a72c66eeee419c3`.
The harness moved from `5fcf11ef` to `a2a4e8e5`. The workflow, build
scripts and verification of the retained assemblies were unchanged.

| Server | Kit paths per root | Load paths per root | Identical copies across two roots | Schedules per root |
|---|---:|---:|---:|---:|
| C# | 21 | 6 | 54/54 | 3,908 |
| Blood | 3 | 1 | 8/8 | 3,908 |
| Native Rattle | 6 | 2 | 16/16 | 3,908 |

Count each file at each path, including repeated libraries, symbols
and runtime configuration. Validate both sets of archive hashes
before [comparing the extracted files](../../1b9c934e/rebuild/#check-the-result-offline).
Use `evidence/server_build/5fcf11ef` for the first manifest and its
`rebuild` directory for the second.

**The machines differed.** For each language, 32 package entries
were unique to the first runner and 28 to the second. The C# and Rattle reports
differed only in timing. In both Blood roots, the third reader during
forced expiry received 2,506,752 correct bytes on the first run and
2,539,520 on the second. The [test at this revision](https://github.com/davidfowl/wirelab/blob/5fcf11ef/conformance/shutdown.py#L36-L59)
requires a nonempty correct prefix shorter than the complete response.
This leaves the separate teardown review open.

**Accept build repeatability for RC9.** Codex reviewer `review24`
independently matched all 20 ZIPs to their own GitHub IDs, sizes and
SHA-256 digests and checked the extracted files. All 12 reports matched
the 20 expected input hashes. The six upload limit runs passed nine
stages each. Both runs passed the same 18 direct pairings and the
[compiled C# writer check](https://github.com/davidfowl/wirelab/actions/runs/52945369184/job/163938208383).
The reviewer checked these results offline. The full uninterrupted
verification and release review remain open.
