[RC8](../) · [Reproducibility #11](https://github.com/davidfowl/wirelab/issues/11)

# Did a fresh runner produce the same binaries?

**All 78 program and supporting file copies matched byte for byte.**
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
| [Native Rattle](https://github.com/davidfowl/wirelab/actions/runs/52934235701/job/163884291377) | 6 | 2 | 16/16 | 3,908 |

Count each file at each path, including repeated copies of the library,
symbols and runtime configuration. The [original](../archives.csv)
and [rebuild](archives.csv) ZIP digests identify different artifacts.
The comparison covers the extracted files. It excludes package lists,
timed test output and the separate reports from upload admission checks.

The [final job](https://github.com/davidfowl/wirelab/actions/runs/52934235701/job/163902233471)
checked both profiles for all nine direct client and server combinations.
All 18 results matched across runs. Lean checked the compiled C# writer
again. All nine admission checkpoints passed per first adapter.

Codex reviewer `clocks24` independently accepted **artifact repeatability**
for RC8. The reviewer checked both runs against the GitHub artifact IDs,
sizes and digests, compared the contents of all 20 ZIPs and traced each
of the twelve reports to the 20 frozen conformance inputs. This was an
offline comparison of the records and program bytes. The reviewer ran
no downloaded program and did not independently run Lean or approve
deployment.

To repeat, use the [RC6 byte comparison](../../1b9c934e/rebuild/#check-the-result-offline)
with `records` set to `evidence/server_build/97696b55`. Use each run's ZIP digests. The checks
on the same machine and on fresh runners complement one another.
The uninterrupted verification and final review remain separate.

## What changed on the new runners?

The installed package lists matched for C# and Rattle. Blood's first
runner had 32 package entries missing on the second. The second had
28 entries missing on the first. All eight Blood program copies matched.

The two C# and two Rattle conformance reports differed only in timing.
Both Blood reports also recorded a different number of bytes for the
third reader during forced shutdown. It received 2,539,520 bytes on
the first run and 2,506,752 on the second. The [expiry check](https://github.com/davidfowl/wirelab/blob/97696b5577fd0298012d3521e4e7ba100a55830c/conformance/shutdown.py#L36-L59)
requires a nonempty, correct prefix shorter than the complete response.
Both observations meet it. This variation leaves the [separate Blood
teardown decision](https://github.com/davidfowl/wirelab/issues/436) open.
