[RC8](../) · [Reproducibility #11](https://github.com/davidfowl/wirelab/issues/11)

# Did a fresh runner produce the same binaries?

The [first run](https://github.com/davidfowl/wirelab/actions/runs/52919282576)
built RC8 twice per language. The [rebuild](https://github.com/davidfowl/wirelab/actions/runs/52934235701)
started on 31 December 2026 with fresh GitHub runners and the same
source revision, `97696b5577fd0298012d3521e4e7ba100a55830c`. The harness
moved from `13a4c830` to `a816f107`. The release workflow, tool setup,
archive reader and build scripts stayed the same. The standalone Rattle
soak check changed. The shared route function used in the workflow did
not change.

| Server | Kit paths per root | Load paths per root | Matched across both roots | Schedules per root |
|---|---:|---:|---:|---:|
| C# .NET 11 JIT | 21 | 6 | 54/54 | 3,908 |
| Blood | 3 | 1 | 8/8 | 3,908 |

Count each file at each path, including repeated copies of the library,
symbols and runtime configuration. The [original](../archives.csv)
and [rebuild](archives.csv) ZIP digests identify different artifacts.
The comparison covers the extracted files. It excludes package lists,
timed test output and the separate reports from upload admission checks.

To repeat, use the [RC6 byte comparison](../../1b9c934e/rebuild/#check-the-result-offline)
with `records` set to `evidence/server_build/97696b55` and select the
languages recorded above. Use each run's ZIP digests. The checks
on the same machine and on fresh runners complement one another.
The uninterrupted verification and final review remain separate.

The installed package lists matched across the two C# runners.
The Blood runners differed in installed packages. All eight Blood
program copies still matched. Native Rattle and the combined
pair check are pending.
