[Release builds](../) / [Candidate checks #454](https://github.com/davidfowl/wirelab/issues/454)

# Server RC3

**Hold release.** The candidate is [36afed90a746b7d270e275e4166d9ff14231e6fb](https://github.com/davidfowl/wirelab/tree/36afed90a746b7d270e275e4166d9ff14231e6fb).
It includes [the listener simulation fix](https://github.com/davidfowl/wirelab/commit/3b486b794adeeacebc182afb30db2eaf6c87e0f4),
opt-in pressure feedback, shared connection limits and C# request permits.
Fixed admission is still the default. The scope is HTTP/1.1 servers on
Linux x86-64 with .NET 11, Blood and native Rattle.

## What has passed?

The [paired build](https://github.com/davidfowl/wirelab/actions/runs/52682952973)
uses two fresh source directories per language on one hosted runner.
Each pair shares its tools. The schedule count is per directory.

| Job | Compared outputs per directory | Schedules passed per directory | Candidate record |
|---|---:|---:|---|
| [C#](https://github.com/davidfowl/wirelab/actions/runs/52682952973/job/163041225391) | 21 | 3,908 | [dotnet.json](dotnet.json) |
| [Blood](https://github.com/davidfowl/wirelab/actions/runs/52682952973/job/163041224742) | 3 | 3,908 | [blood.json](blood.json) |
| [Native Rattle](https://github.com/davidfowl/wirelab/actions/runs/52682952973/job/163041225943) | 6 including verdicts | 3,908 | [rattle.json](rattle.json) |

## Where did strict verification stop?

The [first strict run](https://github.com/davidfowl/wirelab/actions/runs/52682949248/job/163041215115)
failed on 30 December 2026 in the [connection budget controls](https://github.com/davidfowl/wirelab/blob/36afed90/tests/server/admission/connection_budget/check.py#L95).
After C# and Blood, Bazel could not run Rattle's `hash_library.sh` when
building the altered program in a temporary directory. The sandbox
could not traverse the runner's home directory. The Rattle control
never ran. No result from later steps can be inferred.

The [workflow correction](https://github.com/davidfowl/wirelab/commit/b0365fd051553415589b684d309304e088642a87)
checks access before starting the suite. The successor also changes the
server's [waiting reply handling](https://github.com/davidfowl/wirelab/issues/436).
Leave RC3 on hold and qualify the successor separately.

## What did we check after download?

All three build jobs ran on 30 December 2026, attempt 1. The ZIP digests
come from GitHub's artifact metadata. The uploads have 30-day retention.

| Archive | Artifact ID | ZIP SHA-256 |
|---|---|---|
| candidate-dotnet | 18213001000 | `71c2b1c2a0723c3e52b565ff5ef6782ac5675482ea9c1b95b8b4df5ca023cb0f` |
| candidate-blood | 18212662443 | `304b55dd0eeac9cef2d572fe0c8173b7123e9b9aa2d8eac5120b5cf9972e1e97` |
| candidate-rattle | 18214561596 | `c89904570b34cc92baf093c32ec230e10c88d1415b1aba00fc6e7585ef75daf5` |

The [archive check](../download.py) verified all 44 .NET, eight Blood
and 14 Rattle checksum entries. All three Rattle programs matched their
separate verdict files in both builds. The six reports each covered 374 profile schedules,
48 request body schedules and 3,486 server handoffs. All eight copies of
`Http11.dll` matched. Codex reviewer `rc3_receipts` independently reconciled
the ZIPs, records and schedule counts offline. This establishes consistency
of the downloaded evidence. A [second reviewer](review/) ran all 42 selected
admission and pressure schedules on the archived programs. The commands
and ordered observations matched both sets of reports.

## Does the compiled library follow the rule?

For C#, Lean 4.19.0 accepted `EOFIL`, `HeadEOF` and `WriterIL` for
the first archived `Http11.dll` from the Checks directory. Its SHA-256 was
`59f130091bc2e858804d9a7e8b2e5ddabf2349908b16287ba4a189c731a54094`.
The [checker](../../check-error-writer.py) matched the 21 files and
the same directory's server report before and after inspection. It
built the two metadata readers with SDK 11.0.101. It kept the downloaded
server bytes throughout.

For example, when a peer closes partway through a request, the server
can send its empty 400 before committing a reply. After commitment it
must close without sending a second status line. The [proof](../../../verification/error_writer/)
checks selected compiled branches, the awaited error write and the
response bytes under the reader's interpretation. It assumes the
metadata extraction and runtime behavior. It cannot establish delivery
to a socket or the lifetime of every application callback.

For Blood, the first archived `tests/library/blood/checks` passed
[36 final-read schedules](../../../tests/library/blood/late_reads.blood).
The three handler paths, two framings and two split choices give 12
cases each for timely completion, expiry and cancellation. If the
last read returns bytes after cancellation, earlier data stays visible
and the application receives no new result from that read. The check
also requires exactly one reported outcome. The [historical controls](../../check-late-read.py)
use altered builds and are separate from this RC3 result.

Native Rattle's [deadline checks](../../../tests/library/rattle/)
vary the clock. They cannot tell us what a handler sees if actual
cancellation races that final read. Keep that part of [#6](https://github.com/davidfowl/wirelab/issues/6)
open.

To reproduce, use the candidate checkout and a separate directory per
verified ZIP. Set `dotnet_root` and `blood_root` to their absolute paths.
Copy the candidate's `conformance/` directory into `dotnet_root` beside
the first report. Restore execute permission to the Blood checks.
Verify the program hashes against the records above before and after.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
python3 -B evidence/check-error-writer.py --tested-kit "$dotnet_root" \
    --record "$dotnet_root/dotnet.json"
python3 -B tools/netns.py timeout 60 "$blood_root/tests/library/blood/checks" --late-reads
```

## How long did a waiting request wait?

The [14 admission checks](../../../tests/server/admission/handover/window/#test-a-new-blood-build)
passed on the first Blood example. **Both split runs missed the original
one-second end-to-end target.** The existing service rule protects all
eight owners of partial requests. Each needs its last suffix before it
can finish. The earliest such send is a lower bound on time at capacity,
so the remaining interval bounds service after a vacancy from above.

| Run | Total wait | Service upper bound |
|---|---:|---:|
| Busy, whole requests | 16.552 ms | 16.552 ms |
| Split | 1,014.679 ms | 1.567 ms |
| Split with timing trace | 1,015.839 ms | 1.518 ms |

The [recording](blood-admission.txt) retains all 14 results. With 512
places and eight arrivals the server retired eight peers and served the
next GET on all 512 connections. Keep the [original RC1 results](../819e2e5d/)
and the [RC2 results](../75667cb5/) separate.

To reproduce, extract the first `examples/blood/hello` from the matched
archive, restore execute permission and check its digest against
[blood.json](blood.json). From the candidate checkout with the project
tools, run the following with the absolute path to that example. This
record used Linux 6.18.64 x86-64, Python 3.12.14 and private loopback.

```sh
source env.sh
python3 -B tools/netns.py taskset -c 0,1 python3 -Bu -m tests.server.admission.handover.window.qualify "$example"
```

## Can the libraries talk to one another?

The [nine pairs](interop/) passed 27 direct trailer uploads and all 54
counted Upgrade echoes through Go and nginx. All 33 nginx CONNECT
outcomes matched. Closing the sending side early delivered the entire
echo 18/18 times through Go and 5/18 times through nginx.

The three [RC3 stores](interop/#do-the-stores-agree-with-the-reference-servers)
passed all 255 cases. The comparison uses the saved Kestrel, Go, Node
and nginx observations. The driver and reference files were unchanged.

## Can a stopped listener give back someone else's bytes?

[All six shared upload checks](refund/) passed. With three of four bytes
still in use, each server refused a two-byte upload, granted one byte and
let the original upload finish. This bounds logical reservations in the
two tested schedules. Process memory under load remains a separate gate.

## What if the example stops?

The [local nginx fallback](rollback/) kept all 8,237 C# and Blood client
replies correct through two upstream failures. Neither example received
another attempt after the switch turned off. **The Rattle rehearsal
stopped early** after 2,000 correct client replies. We cannot
tell whether the origin exited, the monitor finished or both. The planned outage
and rollback checks did not run for Rattle.

## What remains?

The strict failure and the early stop both prevent qualification.
Interoperability, sustained resource limits and rollback still
need evidence on these artifacts against a named deployment. [RC2](../75667cb5/)
is a comparison point. No earlier candidate has production clearance
as a rollback target. See the [release gates](../../../docs/READINESS.md#production-exit-criteria).
