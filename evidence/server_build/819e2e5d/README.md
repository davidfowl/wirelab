# Server RC1

**Hold for release.** [819e2e5d](https://github.com/davidfowl/wirelab/tree/819e2e5d66ccda912ffbd5668a054c409a16862b)
is the frozen source for this run. All nine native client and server pairs
exchanged requests successfully. The same source missed a .NET shutdown
check and Blood's one-second admission target. The
[release criteria](../../../docs/READINESS.md#production-exit-criteria)
keep unexplained misses open even when the next attempt passes.

We tested the C#, Blood and native Rattle server libraries through
their public examples, library checks and store applications on Linux
x86-64. These results exclude Native AOT, the C17 experiment and
any production deployment. The [listener trial](https://github.com/davidfowl/wirelab/tree/62bf5448/tests/server/admission/handover/window#after-compilation-stopped)
is outside RC1. Any change to a server needs a new pin and new results.

| Gate | What RC1 establishes | Still open |
|---|---|---|
| [#6 HTTP behavior](https://github.com/davidfowl/wirelab/issues/6) | Complete paired server runs, dispositions for the selected RFC sections | Shutdown timing under load, remaining I/O and cancellation obligations, client TLS and proxy work |
| [#8 Interoperability](https://github.com/davidfowl/wirelab/issues/8) | Nine live pairings, four reference origins, two proxy configurations | Repeat on the intended deployment path and independently rebuilt release artifacts |
| [#303 Blood admission](https://github.com/davidfowl/wirelab/issues/303) | The trial limits excess closures on the recorded workload | Two one-second misses with every slot occupied by a partial request |

## What needs a decision?

* **.NET shutdown.** The first copy passed all 3,908 schedules. In the
  [second copy](dotnet-shutdown.json) the observer started waiting for the
  read report 955.532 ms after stop and checked it at 1,836.660 ms. The
  [check](../../../conformance/shutdown.py) requires a time below 1,350 ms
  for a 1,000 ms grace period. Eight shutdown schedules passed before
  `shutdown.read.expire` stopped that profile. The other five profiles,
  request reads and handoffs passed. The control pipe cannot tell when
  the timer fired or the handler caught cancellation. Keep this result
  with [#10](https://github.com/davidfowl/wirelab/issues/10).
  In the [second attempt](dotnet-inconclusive.json) the first copy
  again passed all schedules. The second reached 21 shutdown passes.
  In `shutdown.olderFixed.expire`, setup consumed the separation between
  the reader deadlines. The run cannot establish which reader expired.
* **Blood admission.** With 512 places occupied, eight new arrivals cost
  64 idle owners their connections. With eight places occupied by partial
  requests, the ninth client's deadline expired before any place opened
  in [two traced runs](https://github.com/davidfowl/wirelab/blob/cb64b390/tests/server/admission/handover/window/first_accept/README.md#server-rc1-measurements).
  Those cases require different fixes. Restricting idle retirement cannot
  release a place occupied by a request in progress. After compilation
  the trial retired eight idle peers for eight arrivals. Both split runs still took over
  a second, at 1,004.839 and 1,001.122 ms. The spare place in the control
  changes the capacity. It cannot qualify the eight-place
  listener for [#303](https://github.com/davidfowl/wirelab/issues/303).
* **Proxy behavior.** If clients send FIN before the last echo, the
  upgraded connection has to carry bytes in the other direction after
  FIN. Select a deployment path that supports this if the application
  needs it. Recheck that path on the chosen configuration.

## Server builds

Each pair produced identical files. Both independent output directories
passed all 3,908 server schedules in a complete paired run. The checks
reject shared output files and recheck inputs and hashes around each run.
The six passes repeat the same coverage. They cannot explain the other
shutdown results.

| Paired report | Files checked per build | Completed runs |
|---|---|---:|
| [C# on .NET 11](dotnet.json) | 21 files including library copies, 15 distinct names | 2 × 3,908 |
| [Blood](blood.json) | Hello, checks and store | 2 × 3,908 |
| [Native Rattle](rattle.json) | Three executables with three separate matching verdicts | 2 × 3,908 |

The successful .NET and Blood runs used CPUs 2–3 and 0–1 respectively
after compilation. Rattle ran on 2–3 while the last builds finished.
All three used the original deadlines. The [55-file manifest](interop/SHA256SUMS)
includes the server adapters and client and comparison programs.
We checked the adapter hashes against the paired records.

[How the schedules are counted](../README.md#what-runs-in-each-build)
explains the six profiles, 48 request reads and 3,486 handoffs per
complete run. The pressure profile uses 128 places on C# and eight on
Blood and Rattle. No timing comparison between languages follows from
those runs. A passing pressure profile does not include the admission
workload above.

[Other machines](other-hosts.md) built the same C# files and the same Rattle
store. Blood's differ, because its output follows the LLVM and GCC installed.

## Interoperability

[Commands and configuration](interop/BUILD.md) · [Versions](interop/toolchains.txt)
· [SHA-256 manifest](interop/SHA256SUMS)

| Exercise | Result on RC1 |
|---|---|
| [Three clients × three servers](interop/clients.txt) | All nine pairs passed five ordinary exchanges, Expect with a successor, and four 262,171-byte streamed echoes with a successor. |
| [Upload trailers](interop/upload-trailers.txt) | All nine pairs delivered zero, one and three fields in separate uploads. |
| [Direct CONNECT and Upgrade](interop/handoff.txt) | 54 verified echoes, 36 through the public handlers and 18 through the direct fixtures. |
| [nginx CONNECT](interop/connect.csv) | All 33 rows matched the [recorded expectations](../../../comparison/connect/results.csv). The strict clients declined the closing 200. Explicit compatibility mode completed the tunnel and successor. |
| [Upgrade through two proxies](interop/upgrade.csv) | Clients waiting for exactly 262,171 bytes got every byte in all 27 Go and 27 nginx runs. |
| [Seven application stores and client replay](interop/boundary.txt) | 85 cases per origin. 595 total, including 16 Lean histories and four TLC offer pairs per origin. Three clients replayed the resulting responses in 627 further checks. |

**What changed when a client finished writing first?** With early FIN,
Go delivered 18 of 18 full echoes and nginx delivered three of 18.
The [independent FIN control](interop/after-fin.txt) read `OK` through Go
and EOF through nginx. A counted echo and a protocol that relies on a
half-close have different requirements. These are observations for the
tested proxy configurations. No upstream scheduling inference follows
from downstream byte order.

**Where did servers differ?** In 245 sequential PUT/GET cases,
242 PUTs succeeded. The three WireLab stores each rejected a PUT with
a chunk extension, closed, then returned 404 for a fresh GET. The four
reference stores accepted the extension. That is a deliberate
[restriction on accepted input](../../../spec/EXTENSIONS.md).
WireLab sent response trailers only on offer,
Kestrel never sent them, and Go, Node and nginx always did on these cases.
The test cannot see whether nginx delivered request trailers to an
application. Node omitted a HEAD length and used chunked framing on 205.
Go changed the order of trailer names while keeping values for one
name in order. Successor messages remained readable.

Client replay served the captured bytes over separate connections to
each client. Across 21 combinations it checked 270 length pipelines,
42 field pipelines, 189 section replays and 126 early EOFs. This is
separate from the nine live pairings. Neither check exercises a deployed
proxy chain, TLS termination or a sustained workload.

The [full project run during builds](project-during-builds.json)
covered all eleven network profiles on each public implementation.
Blood and native Rattle passed all eleven. C# passed ten. The observer
completed `shutdown.trailers.deadline` at 1,608 ms against the same
1,350 ms threshold, this time measured from the paused body read.
This is a separate clock from `shutdown.read.expire`. The additional
direct fixtures each expose only the ten client schedules. Their other
profiles and application adapters appear as untested.

The [repeat after compilation](project-after-builds.json) used the
same manifest, inputs, required adapters and CPU pair. Each library
passed all eleven profiles and fifteen additional modes. The report
counts **59,613 successful schedules**, including ten client cases on
each of three direct fixtures. Those schedules overlap the server-only
runs. The first project run recorded 59,601 successful schedules and
one failed profile. A repeat cannot establish why the timing changed.

## What does the evidence establish?

The [RFC inventory](../../RFC9112.md) classifies 118 server requirements
in its stated sections. 108 cite public tests, two rely on a fixture
or proof and eight document an exception. Of 96 client requirements,
86 cite public tests and ten document an exception. The
[checker](../../check-rfc9112.py) found all 261 referenced tests in the
verification plan and rejected all 19 modified tables. It checks
references. It does not execute those 261 tests or prove that each
assertion matches the RFC.

* Lean 4.19.0 checked `EOFIL`, `HeadEOF` and `WriterIL` against
  `Http11.dll` from the passing first copy. Its SHA-256 was
  `b0028945eca33c982b04556a94868bfbb1abc80f4c3a3b0804fc76218785cf98`.
  [The proof](../../../verification/error_writer/) covers selected EOF
  and error response instructions. It trusts IL extraction and the runtime.
  It cannot settle the shutdown observations above.

* The [TLC protocol checks](../../../tla/check.py) returned the expected
  results for all 27 configurations. The [worker model](../../../tla/check-room.py)
  visited 26,486 distinct states for safety and 14,005 for progress.
  Both safety controls and both progress controls failed as intended.
  Progress assumes weak fairness. A worker that eventually runs can
  still miss a deadline.
* Native Rattle's published executables match the verdict bytes.
  [Build details](rattle-build.md) identify the checked inputs and
  cached stages. Blood's native socket tests observe behavior.
  They supply no machine-code proof.

### Does the timing proof explain the live misses?

As an independent check, `native_rc` reran Lean 4.19.0 and all 12
[admission replay tests](https://github.com/davidfowl/wirelab/tree/cb64b390/tests/server/admission/handover/window/first_accept)
from a fresh archive of `cb64b390`. They passed. The conditional
lower bound of 1,009 ms assumes 39 ordered pauses of at least 31 ms
per owner, a head start of at most 200 ms and no release before the
last suffix. This establishes that such a schedule misses the target
even if exchanges cost nothing. The driver asks for 30 ms. With 30 ms
pauses and a 200 ms lead, a 970 ms wait leaves 30 ms for other work.
None of four older eight-place traces met both timing assumptions.
The replay test injects a synthetic vacancy. The reviewer did not
repeat the live measurements. The RC1 misses above use actual elapsed
times and do not depend on the proof's timing assumptions.

## How to repeat

Use Debian 13 on x86-64 with Python 3.12.14, SDK 11.0.101, runtime
11.0.1, Blood 0.0.19, LLVM 19 and native Rattle at `3237c149`.
We built in separate directories on one host with a four-CPU quota,
set `DOTNET_PROCESSOR_COUNT=2`, and used isolated loopback namespaces.
Compilation and other suites overlapped some socket runs. The measurements
include scheduling delays. We did not adjust the deadlines.

For the full project run, use the [interop build](interop/BUILD.md),
verify `sha256sum -c SHA256SUMS` in that tree and run the
[project command](../../../conformance/README.md#replay-a-project-in-ci)
with every required adapter flag. Run it inside `python3 tools/netns.py`
and verify the hashes again afterwards. The server-only command does
not run the extra client checks.

Follow [the paired build commands](../README.md#run-it) from a checkout
of the frozen source. Use the following values and compare against this
directory in a separate checkout containing the results.

```sh
pin=819e2e5d66ccda912ffbd5668a054c409a16862b
export DOTNET_PROCESSOR_COUNT=2
# Inside the loop, after each successful check
cmp "$records/$lang.json" "$out/$lang.json"
```

All 23 tests of the build and coverage checks passed. They cover
omitted schedules and changed or shared artifacts. We used the
[six pinned NuGet packages](../../dotnet_build/result.json)
and the path mapping in [build-dotnet.sh](../../../scripts/build-dotnet.sh).
For Rattle the local run replayed audited actions. The build commands
above request a fresh Bazel build. Keep differences from the replay
for [independent review](https://github.com/davidfowl/wirelab/issues/11).

```sh
python3 -B evidence/check-rfc9112.py
python3 -B -m unittest evidence.server_build.test_check \
    evidence.server_build.test_coverage evidence.dotnet_build.test_check
python3 -B tla/check.py
python3 -B tla/check-room.py
python3 -B evidence/check-error-writer.py --tested-kit "$out/dotnet/left" \
    --record "$out/dotnet.json"
```
