# Which server passed the suite?

[**Server RC12 at d51511ae**](d51511ae/) has **3 of 7** decisions for the
private C# origin behind nginx. HTTP behavior, [proof coverage](d51511ae/reader/)
and interoperability passed. [Azure measurements](d51511ae/resources/azure/)
meet both allocation limits. David accepted the observed resting
memory behavior. [Peak accounting](d51511ae/resources/azure/#what-did-we-accept)
still needs review. Further C# memory tuning belongs in
[#296](https://github.com/davidfowl/wirelab/issues/296).

[**Server RC11 at d994cb7c**](d994cb7c/) is built. Both clean runs made the
same 78 file copies, and all 12 builds passed the server suite. The C#
private origin has **2 of 7** decisions: HTTP behavior and interoperability.
RC10's decisions do not carry over.

[**Server RC10 at b9923a21**](b9923a21/) is on hold. The private
C# origin behind nginx has **4 of 7** [decisions](../../docs/READINESS.md#production-exit-criteria).
HTTP behavior, [proof coverage](b9923a21/reader/#independent-decision) and interoperability passed. Resources were accepted
with one [allocation exception](b9923a21/resources/#resource-decision-for-the-private-origin).
Both clean builds reproduced all
78 file copies. [Strict part 1](b9923a21/#why-did-strict-part-1-stop)
stopped in a background test client. No server is approved for production.

[**Server RC9 at 5fcf11ef**](5fcf11ef/) is on hold. All three
[strict jobs](5fcf11ef/#why-did-the-blood-proof-check-stop) stopped
when the Blood proof check expected an immediate branch. RC10 updated
the check to follow the saved decision.

[**Server RC8 at 97696b55**](97696b55/) is on hold. Qualify C# on .NET 11
JIT first for the private nginx origin. [All six builds](97696b55/results.md)
passed the server suite. C# passes the HTTP behavior and interoperability
decisions for this route. [Strict part 1 failed](97696b55/#why-did-part-1-stop)
in a rustc compatibility check. All three servers remain on hold.

[**Server RC7 at 536dad52**](536dad52/) added exchange counts to the
load applications. Strict verification failed in part 3. No paired builds ran.

[**Server RC6 at 1b9c934e**](1b9c934e/) passed all three strict jobs
and 3,908 schedules on each of six builds. Independent archive review,
all nine direct pairs in both profiles and the nginx fallback rehearsal
passed. Hold production release pending the [remaining decisions](../../docs/READINESS.md#production-exit-criteria).

[**Server RC5 at e204023f**](e204023f/) is on hold. All three strict
jobs stopped when an offline replay ran out of results for the fourth
admission trial. No paired builds ran. The corrected replay passed
fast CI on a later revision.

[**Server RC4 at b0365fd0**](b0365fd0/) is on hold. All six builds
passed 3,908 schedules each. All three examples passed the
[nginx fallback rehearsal](b0365fd0/rollback/). [Strict verification](b0365fd0/#where-did-strict-verification-stop)
failed in parts 1 and 2. Part 3 passed. Only its runner built the Blood
policy tool all three needed. Require the [Rattle admission fix](https://github.com/davidfowl/wirelab/issues/478)
in the next candidate.

[**Server RC3 at 36afed90**](36afed90/) is on hold. All six builds
passed the server suite. All nine pairs passed the counted proxy
exchanges. Blood passed its admission checks with two end-to-end misses.
The Rattle rollback rehearsal stopped before the planned outage.
[Strict verification stopped](36afed90/#where-did-strict-verification-stop)
while building a Rattle control in the CI sandbox.

[**Server RC2 at 75667cb5**](75667cb5/) passed 3,908 schedules on
each of six builds and all nine pairings. The [independent review](75667cb5/review/)
confirmed all 42 selected admission and pressure schedules. Hold release.
The clean-machine verification stopped at a C# simulation build error,
and RC1's shutdown miss remains unexplained.

[**Server RC1 at 819e2e5d**](819e2e5d/) passed 3,908 schedules on
each of six builds and all nine client/server pairings. Release is on
hold. The record includes .NET shutdown and Blood admission misses.

[**f6bc52f2**](f6bc52f2/) passed the same 3,908 schedules on two builds
of each server after the queue, handoff and C# writer changes. The records
below describe the previous revision.

**All six builds passed 3,908 schedules each at `ca6abbd3`.** The
artifacts matched within each language. One [additional .NET run](#one-inconclusive-net-shutdown)
was inconclusive. [Independent release review](https://github.com/davidfowl/wirelab/issues/11)
remains open.

The server suite starts **three different programs** per language. A correct
hello-world example tells us little about the executable serving a full
response queue. This check compares two builds of every program the
[server suite](../../conformance) starts, then runs both copies on loopback.

[Can a second machine reproduce the nightly binaries?](hosted/) Across three
revisions we matched all six .NET assemblies and none of the three Blood
executables. Those runs used the mixed-traffic adapters.

## Did the three machines verify the same revision?

Paired builds can run while strict verification is pending. Keep every
result provisional. A failed strict run leaves the candidate on hold
even if all six builds pass. Never transfer results to a different
revision. Before accepting the paired builds, check that all three jobs in
[one strict run](../../docs/guide.md#the-whole-verification-in-ci)
succeeded in the same attempt. The workflow can run
from a different commit than the source it checks out. Use the full
workflow commit for `workflow` and the requested checkout for `revision`.

For [#482](https://github.com/davidfowl/wirelab/issues/482) and later runs
with `part.txt`, download the three log ZIPs from that attempt. Preserve
their names, for example `verify-1-1.zip` for part 1 of attempt 1.
Supply the SHA-256 digests published by GitHub in part order. From a
trusted checkout with the same splitter, run

```sh
python3 -B -m evidence.server_build.strict "$directory" \
  --run "$run" --attempt "$attempt" --revision "$revision" --workflow "$workflow" \
  --digests "$first" "$second" "$third"
```

The [reader](strict.py) checks the ZIPs, the source commit in each
machine record and a common Rattle compiler digest. It regenerates
each strict script from the selected revision and compares its exact
bytes by digest. It requires three nonempty logs and three zero exits.
A missing exit leaves the check incomplete. The [controls](test_strict.py)
include a script from another part and an exit of 127 with fresh ZIP
digests. No archived program runs.

The reader trusts the workflow to run the script it records. Review
the job conclusions, tool versions, compiler pin and any skips in
the traces separately. Earlier archives, including [RC4](b0365fd0/),
need the Actions logs to identify the part, mode and exit status.

## What runs in each build?

| Program | Work checked | Schedules |
|---|---|---:|
| Public example | Request parsing and connection reuse, storage boundaries | 297 + 28 |
| Library checks | Streaming, admission and shutdown | 11 + 4 + 24 |
| Store | Pressure and recovery | 10 |
| Library checks | Request body reads and server handoffs | 48 + 3,486 |

Each build must pass 3,908 schedules. The handoff schedules account for
89% of the total. Repeating those schedules on different builds checks
repeatability. It does not increase protocol coverage. The pressure
profile uses 128 slots for .NET and eight for Blood and Rattle. These
are correctness checks at the configured limits. They cannot rank speed.

## Which program receives the mixed traffic?

The [mixed workload](../../bench/soak/origin/) needs a fourth executable.
The example, store and library checks do not serve those routes.
Starting with [#477](https://github.com/davidfowl/wirelab/issues/477),
the [release job](https://github.com/davidfowl/wirelab/blob/d51511ae8699eb29d245fb567d4023be4c765568/.github/workflows/release-build.yml) builds
the load app in both trees after checking the original kit. The
`candidate-*` ZIPs keep their existing layout. A separate
`load-<language>` ZIP holds the two apps under `apps/` and
`apps/longer-right/`, plus `soak.json`.

[The builder](soak.py) checks the original inputs and outputs around
each build. It requires distinct output files with matching hashes.

| App | Link to the candidate |
|---|---|
| C# | Extract the Probe project from the requested commit and build against the compiled library. Both DLLs contain the revision. The copied Http11 DLL and symbols must match the conformance record. |
| Blood | Build the soak package from the existing Blood snapshot using the same compiler and removal of the ELF comment. |
| Native Rattle | Build `:soak` in the existing Bazel workspace. Require a separate matching verdict file. |

The two native programs link their own copies of the library. The
workflow checks their build inputs. Only C# compares a separately
loaded library byte for byte. Tools and caches are shared between roots.

Each staged copy must pass the [same route checks](../../bench/soak/rattle/routes.py)
for echo, downloads, fixed and chunked uploads, shared credit, reuse
and clean drain. These checks add no schedules to the 3,908 above.
A failed check stops the job. When available, the failure record
names the completed roots and the exception type. An interrupted
job may leave no record. The pairs job downloads all six ZIPs and
checks each load app against its matching candidate.

**Which limits did the route checks use?** Both copies now start with
the [origin profile](../../bench/soak/origin/slots/) of 64 connection
slots and 32 MiB of shared upload credit. The load record stores
`route_args` in command order after the port. C# takes `64 33554432`.
Blood and native Rattle take `64 33554432 64`. Their first 64 is a
worker count. Omitting the last argument leaves 512 connection slots.
The [download check](soak.py) requires the same arguments. Use the
original workflow revision to check older archives.

New builds also exercise both copies with `--outcomes` after the same
arguments. Both must report 14 completions and zero in every other
category after drain. Only then does the record include `outcome_args`.
An RC6 load ZIP still works for the original controls. Selecting it with
`"collect_outcomes": true` fails before launch because that archive
lacks the [counter check](../../bench/soak/origin/#did-the-origin-count-the-refusal).

### Check a load ZIP offline

First [verify the matching candidate ZIP](#what-should-a-reviewer-download).
Use its original `<language>.json` as `record`. Even reformatting that
file changes its digest. Get the full workflow commit (`harness`),
the requested source commit (`revision`) and the load ZIP's SHA-256
(`digest`, without the prefix) from the same Actions run. Choose
`dotnet`, `blood` or `rattle` for `language`.

```sh
python3 -B -m evidence.server_build.soak --language "$language" \
  --revision "$revision" --record "$record" --verify "load-$language.zip" \
  --digest "$digest" --harness "$harness"
```

The reader checks the exact inventory, both copies and the recorded
outcomes. It runs no downloaded code. GitHub ZIPs lose executable
permissions. The builder checks those before upload. The archive
cannot prove which program a separate load generator contacted.

### Which build did the trial use?

Two programs can have identical bytes and come from different workflows.
Select the full revision, trusted release records, load ZIP and build
root **before** choosing the start time. The [trial reader](trial.py)
checks both copies against the archive digest, candidate kit and load
manifest. It stages one root and checks every file, the launch arguments,
the nginx digest from the interoperability record and the paced template
from the selected Git commit. The commit must be available locally.

From the repository root, set `archives` to the directory containing the
ZIPs and `nginx` to the local executable. This Bash example inspects
the first C# build without starting a program from the archive.

```bash
inputs=(--records evidence/server_build/1b9c934e
        --revision 1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7
        --language dotnet --root left --archive "$archives/load-dotnet.zip")
python3 -B -m evidence.server_build.trial "${inputs[@]}" --nginx "$nginx"
```

Use `dotnet`, `blood` or `rattle` with the matching ZIP. Choose `left` or
`longer-right`. Save the printed fields and add the four [schedule
fields](../../bench/soak/origin/#which-cpu-readings-belong-to-a-traffic-window)
to the same JSON object. Adding `--plan "$plan"` to the inspection
command checks that choice offline.

For local capture, add `--plan "$plan" --capture "$traffic" --samples "$samples" --origin-group "$group"`
to the inspection command. Both output paths must be new. The driver
starts its own observer. Supply the absolute path of a fresh, empty
delegated cgroup v2 leaf under `/sys/fs/cgroup`. The host must already
have the requested limits and `cgexec`. Only the origin enters the leaf.
The driver and nginx share its host and stay outside the leaf.

The driver withholds the workload unless the [opening readings](../../bench/soak/origin/#which-cpu-readings-belong-to-a-traffic-window)
pass before the planned start. After drain the driver
rechecks all files before writing the candidate identity in the final
traffic record. A failed final check leaves the observations available
for diagnosis. Replay verifies the ZIP again using the reviewer's inputs.

```bash
python3 -B -m evidence.server_build.trial "${inputs[@]}" \
  --plan "$plan" --replay "$traffic" "$samples"
```

Exit 1 retains a definite miss. Exit 2 indicates inconsistent, missing
or uncertain evidence. Exit 0 from replay covers only the [combined
checks](../../bench/soak/origin/#which-cpu-readings-belong-to-a-traffic-window).
A recorded root identifies the driver's selection. File comparisons
cannot independently establish which process answered, verify the host
runtime, or establish production readiness. Local capture still requires
one clock and cannot qualify the separate-host profile.

### Can two nginx workers share one origin limit?

[RC6 passed on all three origins](1b9c934e/interop/#what-happens-to-request-57).
Use the [archive runner](edge.py) to repeat this check on a new candidate.
It verifies both copies in the load ZIP and launches the first. The
[capacity check](../../bench/soak/origin/capacity.py) observes upload
credit at the origin and checks the order of attempts in the nginx log.
A local 503 must have no upstream attempt.

Start with trusted binaries and a verified release directory in the
[same layout as RC6](1b9c934e/). Set `records` to that directory.
Keep the original candidate JSON, the matching load JSON in `load/`
and the GitHub artifact hashes in `archives.csv`. Set `nginx` to the
local executable and `nginx_digest` to its independently checked SHA-256.
Choose a fresh output file for each language.

```sh
python3 -B tools/netns.py python3 -B -m evidence.server_build.edge \
  --language "$language" --revision "$revision" --records "$records" \
  --nginx "$nginx" --nginx-digest "$nginx_digest" \
  --archive "load-$language.zip" --output "$language.json"
```

Require exit zero and retain partial results on failure. Replay a saved
result with the same revision, language, records and nginx digest. Replace
`--nginx`, `--archive` and `--output` with `--replay "$language.json"`.
Replay checks the summary against the manifests and current template.
Only the live driver checks the response bytes and upstream attempts.

### How do we check a change of release?

Run the [same drain and refill schedule](../../spec/vigil/edge_capacity.vigil)
with two verified load archives for the same language. The old origin
receives the initial uploads and the shutdown signal. The replacement
takes the new traffic. Both use 64 connection slots and run with outcome
reporting off so older builds can take part.

```sh
python3 -B tools/netns.py taskset -c 0,1 python3 -B -m evidence.server_build.edge \
  --reload --drain --language "$language" \
  --records "$old_records" --revision "$old_revision" --archive "$old_zip" \
  --replacement-records "$new_records" --replacement-revision "$new_revision" \
  --replacement-archive "$new_zip" --nginx "$nginx" \
  --nginx-digest "$nginx_digest" --output "$out"
```

For rollback, swap the two sets of inputs and use a fresh output path.
Each invocation checks one direction. The revisions, ZIP hashes and load
program hashes must differ. The HTTP library itself may be unchanged.
To replay, keep both sets of records and revisions, omit both archives
and `--nginx`, and replace `--output "$out"` with `--replay "$out"`.
The [offline tests](test_edge.py) simulate both directions. A release
decision still needs live evidence and an approved fallback.

### What has run locally?

On 30 December 2026 the [harness](https://github.com/davidfowl/wirelab/commit/1ca6b8dc77951b176763b4a02f88a163db843a2d)
passed one route check per language on private Linux loopback. A
local C# build from [RC4](b0365fd0/) first stopped because its feed
lacked the example's Native AOT packages. Completing the example
and store with the available package cache matched all 15 recorded
kit hashes. The Probe used the matching library. Its DLL SHA-256 was
`4a1d8f0429b2d8d994bdcd99dd0f1cc63ac068db6073375658c91a7b1b266ee7`.

Blood and Rattle used the [older apps](../../bench/soak/arrivals/SHA256SUMS).
Blood check and lint also passed on the RC4 sources with lint advice.
[Offline tests](test_soak.py) exercise both roots and altered downloads.
For [#482](https://github.com/davidfowl/wirelab/issues/482), the launch
test failed on both native commands before the explicit limit. With
the fix, the route checks and drain passed once per [local
application](../../bench/soak/origin/slots/SHA256SUMS). All file hashes
matched before and after. The archive test rejected a 512-slot record
even after recomputing its ZIP digest. The route checks alone cannot
show that a listener enforces its limit under pressure.
The hosted paired load builds remain untested. No sustained run or
deployment took place.

## One host, two roots per language

On 28 December 2026 we tested
[ca6abbd3](https://github.com/davidfowl/wirelab/tree/ca6abbd39dac38d278b8829fdc7788c225ee4b32)
on Debian 13 x86-64 with Python 3.12.14 and four CPUs. We built in
parallel and serialized the socket runs. The JSON records list the
common output digests and schedule counts **per root**. The check for
shared files across roots was added after these runs and exercised
with deliberately linked outputs.

| Record | Compared in each root | Build inputs |
|---|---|---|
| [.NET 11](dotnet.json) | 21 files, 15 distinct names including the library copies | SDK 11.0.101, fresh restores from the [six recorded packages](../dotnet_build/result.json), [path mapping](../../scripts/build-dotnet.sh) and server GC |
| [Blood](blood.json) | `hello`, `checks`, `store` | Blood 0.0.19, Clang and LLD 19.1.7 on Debian with GCC 14.2.0. Each application ran check, lint and build in order in a fresh tree. |
| [Native Rattle](rattle.json) | `hello`, `handler_checks`, `store` and their three verdicts | Installed compiler and cached Bazel dependencies. See the replay limits below. |

The six .NET package digests were checked separately against the linked
record. The build command accepts a local feed without authenticating it.
The Blood and Rattle compiler hashes matched the [clean rebuild record](../CLEAN-REBUILD.md#hashes-compared-with-the-record).
For Blood we set `BLOOD_CC` to the LLVM 19 clang executable, put that
tool directory first on PATH and set `BLOOD_LD=lld`. Linker and startup
files can affect the output even with the compiler pinned.

For Rattle we replayed the cached Bazel action graph
`085c5cb715835b0b3c228aca0e2f940193b2cffe0434a697a14a5764efe75ab1`
after [auditing it](../check-rattle-plan.py) and comparing dependency
sources, the module and its lock. The newer BUILD file added an unrelated
`reuse_marks` target. With compiler source `3237c149`, each root reran
the HTTP library checks and the three programs' proof, verdict and
publish actions. External and typed dependencies came from the cache.
The command below asks Bazel to build from source. We have not compared
that fresh Bazel build with the replay on this host.

### One inconclusive .NET shutdown

A further pair built with [build.py](build.py) matched all 15 .NET
digests. An additional run on the first copy stopped at
`shutdown.olderFixed.finish` with 20 of 24 shutdown schedules passed.
The [observer](../../conformance/shutdown.py) reported that reader setup
consumed the deadline separation. With a 2,400 ms read budget, 1,200 ms
age and 1,800 ms grace, the measurement needs distinct windows for the
old and young readers. Rattle was compiling concurrently. The observation
cannot tell us whether the server would have closed the right reader.

With no other build running, we rebuilt once more and compared all 15
digests to the first pair. All 3,908 schedules passed with unchanged
limits. Lean 4.19.0 then checked `EOFIL`, `HeadEOF` and `WriterIL` on
the extracted portions of that same [Http11.dll](dotnet.json).
These [checks](../../verification/error_writer/) cover selected error
paths. They say nothing about CPU availability or shutdown timing.

## Run it

Use a trusted commit on Linux x86-64 with the [project toolchains](../../docs/guide.md#toolchains)
and Python 3.11 or newer. Build outside the network namespace. The .NET
step fetches the SDK's packages unless you supply a local NuGet directory
with `--feed`. Rattle needs the native compiler in the sibling `.tools`
directory. The [build script](build.py) gives each language two fresh
trees with different path lengths. Keep the directory for inspection.

```bash
set -euo pipefail
source env.sh
pin=ca6abbd39dac38d278b8829fdc7788c225ee4b32
out=$(mktemp -d)
export DOTNET_PROCESSOR_COUNT=4
unset BLOOD_DB BLOOD_STORE_BRANCH BLOOD_OBJ_CACHE
export BLOOD_CC="$(command -v clang-19)" BLOOD_LD=lld
# Put the matching ld.lld first for Blood.
export PATH="$(dirname "$(realpath "$BLOOD_CC")"):$PATH"
for lang in dotnet blood rattle; do
    python -B -m evidence.server_build.build --language "$lang" \
        --revision "$pin" --work "$out/$lang"
    python tools/netns.py python -B -m evidence.server_build.check \
        --language "$lang" --revision "$pin" \
        --roots "$out/$lang/left" "$out/$lang/longer-right" > "$out/$lang.json"
    cmp "evidence/server_build/$lang.json" "$out/$lang.json"
done
```

If network namespaces are unavailable, coordinate exclusive loopback
use and omit `python tools/netns.py`. For another revision, change
`pin` and compare against a record for that commit. A difference from
the saved record calls for a check of the inputs, toolchain and linker.
The two local builds must still match. Each run saves its full report
as `server-report.json` beside the source directories in its build tree.

The .NET record also works with the [compiled writer check](../../verification/error_writer).

```bash
python -B evidence/check-error-writer.py --tested-kit "$out/dotnet/left" \
    --record "$out/dotnet.json"
python -B -m unittest evidence.server_build.test_check \
    evidence.server_build.test_coverage evidence.server_build.test_retain \
    evidence.dotnet_build.test_check
```

## Can each client reuse a connection to each server?

After all three builds succeed, the [release workflow](https://github.com/davidfowl/wirelab/blob/d51511ae8699eb29d245fb567d4023be4c765568/.github/workflows/release-build.yml)
downloads the three candidate ZIPs from the same run. The [pair checker](pairs.py)
checks both roots against the requested revision and stages the first
builds together. It compares their files before and after the exchanges.
The harness comes from the workflow checkout. No library gets rebuilt.

Each ordered pair runs [streaming echoes](../../tests/library/clients.py)
and [request trailers](../../tests/library/upload_trailers.py).
The separate `pairs` artifact contains one status per pair and profile.
The first failure stops the run. Later rows remain skipped. An interruption
may leave a row running or prevent upload. Require the job to pass and
check all 18 rows. See the [RC4 example](b0365fd0/#did-all-nine-pairs-reuse-their-connections).

To repeat on trusted archives, place the three ZIPs in a directory
as `dotnet.zip`, `blood.zip` and `rattle.zip`. Save their GitHub digests
as the corresponding `.sha256` files, one hex string each. From the
recorded harness checkout, set `revision` to the full candidate commit
and `archives` to that directory. Use an unused output path.

```sh
source env.sh
unset BLOOD_CHECKS BLOOD_EXAMPLE RATTLE_EXAMPLE
python3 -B -m unittest evidence.server_build.test_pairs
python3 -B tools/netns.py python3 -B -m evidence.server_build.pairs \
  --revision "$revision" --archives "$archives" --output "$archives/pairs.json"
```

To review offline, set `records` to the directory with all three build
records and `report` to the saved result.

```sh
python3 -B -m evidence.server_build.pairs \
  --revision "$revision" --records "$records" --output "$report"
```

Replay checks the candidate, file hashes and complete matrix. Compare
the recorded harness and archive digests with GitHub separately. Only
a live run can check the actual replies.

## How can I check the outcome counters?

Use the same three verified ZIPs as the direct pairings. Set `archives`
to their directory, `records` to the candidate directory containing
`archives.csv` and the three build records, and `revision` to the full
candidate commit. Build [Vigil](../../vigil/) before starting.

```sh
set -eu
export DOTNET_PROCESSOR_COUNT=2
python3 -B tools/netns.py taskset -c 0,1 python3 -B -u -m evidence.server_build.outcomes \
  --archives "$archives" --records "$records" --revision "$revision" > outcomes.trace
vigil/bin/vigil check spec/vigil/native_listeners.vigil
vigil/bin/vigil mutants spec/vigil/native_listeners.vigil
vigil/bin/vigil judge spec/vigil/native_listeners.vigil outcomes.trace --unit ms
```

The [runner](outcomes.py) checks both builds and runs the first
adapter from each ZIP. Keep the exit status and partial trace on failure.
Require all three reports and the final file check. Vigil judges only
the listener marks in the supplied trace. To replay those alone, pass
the [RC6 trace](1b9c934e/outcomes/rc6.trace) to the last command.
See [what the load host can report](1b9c934e/outcomes/).

## Which library did Lean check?

The [release workflow](https://github.com/davidfowl/wirelab/blob/d51511ae8699eb29d245fb567d4023be4c765568/.github/workflows/release-build.yml) uses
the same `dotnet.zip` and GitHub digest as the pairs. The [writer check](writer.py)
validates both builds and their reports against the requested revision
before giving [the reader](../check-error-writer.py) the first build's
Checks copy of `Http11.dll`. All eight copies across the two builds
must match. Only the metadata readers and proof dependencies are rebuilt.

Use the workflow checkout with Lean 4.19.0 and .NET SDK 11.0.101. Set
`archives` and `revision` as above. Only `dotnet.zip` and `dotnet.sha256`
are needed for this step.

```sh
source env.sh
python3 -B -m unittest evidence.server_build.test_download evidence.server_build.test_writer
python3 -B -m evidence.server_build.writer --revision "$revision" --archives "$archives"
```

Require a successful step and match the final log entry to the candidate,
workflow checkout, ZIP digest and library hash. The proof sources come
from the workflow checkout. The server and conformance inputs belong to
the candidate. A failed pairing can leave this check green. Read both
outcomes. A skipped step gives no result.

[EOFIL, HeadEOF and WriterIL](../../verification/error_writer/) cover
selected compiled paths through premature EOF and the awaited error
response. The result depends on the metadata extraction and runtime
assumptions. It cannot establish delivery or replace full verification.

## What should a reviewer download?

For builds using [the updated workflow](https://github.com/davidfowl/wirelab/blob/d51511ae8699eb29d245fb567d4023be4c765568/.github/workflows/release-build.yml),
download each `candidate-<language>` archive into a separate directory.
The first build keeps its original paths. The second starts at
`longer-right/`. Each has its own `server-report.json` with the case
results. The archive also includes `<language>.json` with the shared
build record, the host package list and `SHA256SUMS` for the outputs and
reports. The [RC2 uploads](75667cb5/review/#which-files-do-we-trust)
predate this layout.

The workflow now saves a separate `limits-<language>` artifact for the
first adapter, including partial observations if the check fails. Keep
the original candidate ZIP intact. Use the [RC4 replay procedure](b0365fd0/limits/)
with the candidate's full revision, its extracted directory as `--root`
and the saved `limits-<language>.json` as `--replay`. RC4 itself was
measured locally after download.

| Archive | Outputs per root | What to expect | Checksum entries including two reports |
|---|---:|---|---:|
| `candidate-dotnet` | 21 | Standalone Http11 and all three applications, including their copies of the library | 44 |
| `candidate-blood` | 3 | Example, checks and store | 8 |
| `candidate-rattle` | 6 | Three executables and their three separate matching verdicts | 14 |

1. Check the workflow result and the requested revision. Record the GitHub
   artifact ID and ZIP digest. Run `sha256sum --check SHA256SUMS` in the
   extracted directory and check the entry count above.
2. Compare both sets of files with the candidate record at the reviewed
   commit. Check all copies of each .NET assembly. Compare each Rattle
   executable with its own verdict. ZIP extraction may lose execute bits.
3. Check both reports against the pinned kit with [coverage.validate](coverage.py).
   Compare the returned summary with `serverChecks`. Reproduce the selected
   schedules with the extracted programs and document what was left out.

For the current layout, [download.py](download.py) automates the file
and report checks above. Use the full candidate commit and the digest
from the artifact metadata. Compare its output to the stored record.
For example, after downloading the [RC3 Blood ZIP](36afed90/),

```sh
revision=36afed90a746b7d270e275e4166d9ff14231e6fb
digest=304b55dd0eeac9cef2d572fe0c8173b7123e9b9aa2d8eac5120b5cf9972e1e97
python3 -B -m evidence.server_build.download candidate-blood.zip --language blood \
  --revision "$revision" --digest "$digest" | diff - evidence/server_build/36afed90/blood.json
python3 -B -m unittest evidence.server_build.test_download
```

The [controls](test_download.py) include a changed binary in the second
directory with updated checksums, a missing verdict and another server's
report. The check reads the kit from Git and never runs an archived
program. Check workflow identity and job status separately. The upload
happens before comparison with any previous record.

The [checker](check.py) stages only compared outputs and reports when
given `--keep NEW_DIRECTORY`. It checks the copies again before writing
the checksum list. The workflow skips the candidate upload if building,
testing or staging fails. The job log still records the failure. A
difference from a historical record fails the job **after** upload so
reviewers can examine the difference. A matching checksum list alone
cannot establish provenance or independent compilation.

[Offline controls](test_retain.py) exercise the layout and reject a
missing standalone dependency file, a changed application DLL, a changed
Blood binary, a mismatched Rattle verdict and the wrong server report.

## How could a green result mislead us?

- **Right example, wrong store.** The [validator](coverage.py) compares the
  command in the report and the manifest against the expected executable,
  arguments and slot count. A control changes both copies of the command.
- **Right total, missing case.** Removing one split from a request line
  and adding it to another case leaves the total unchanged. The checks
  require case IDs in order and the counts for each case. Scripted body
  and handoff probes report totals only. We trust their schedule generators.
- **Right report, changed files.** The [runner](check.py) compares archived
  inputs against Git and checks artifact hashes before and after each run.
  It rejects a mismatched library copy, a different Rattle verdict or one
  inode used as both verdict and executable. It also rejects shared output
  files across trees. The controls also swap a
  program while its turn is pending and during a simulated run.

The checker trusts the build commands, compilers, runtime, kernel and
observers. It cannot establish how a supplied binary was produced, detect
a temporary substitution between observations or verify the whole server
from its digest. Keep build provenance with the results.
