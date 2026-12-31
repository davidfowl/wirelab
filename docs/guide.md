# Running the experiments

## Fast checks on main

[Fast server and admission checks](https://github.com/davidfowl/wirelab/actions/workflows/fast-checks.yml)
runs five kinds of checks in **one five-minute Linux job**. A timeout is
a failed check. The [workflow](../.github/workflows/fast-checks.yml)
skips Markdown-only pushes and feature branches. [Documentation links](#documentation-links)
run separately, and a second job runs [every unit test in `verify.sh`](../scripts/ci/units.py),
so a check cannot change without its own test for longer than one push. A manual run on main selects the whole fast set. No scheduled jobs, traffic benchmarks or
compiler bootstraps are part of this workflow.

1. [Server checks](../scripts/ci/server.sh) build the public example and
   handler probe for each selected language. The consumer tests and
   [conformance profiles](../conformance/) check replies, persistence,
   storage, streaming and admission on loopback. C# uses SDK 11.0.101
   and Blood uses 0.0.19. Rattle uses the runner's rustc on the compatible
   sources. Its contracts and native Bazel build remain untested here.
2. [Admission checks](../scripts/ci/admission.py) check a local
   [body credit rule](../spec/CONNECTIONS.md). A request must keep its
   charge through ownership and return it once at cleanup.
   [Lean](../lean/BodyBudget.lean) checks abstract histories given the
   debit assumptions. Moving or losing a refund breaks the lifetime proof
   even when the counter proof holds. [TLC](../tla/Admission.tla) explores
   three peers costing 2, 3 and 2 against capacity 4 with weak fairness of
   Work. It catches stale grants, early refunds and leaks. Dropping Accounting
   hides a leak. The admission profile exercises the actual handlers.
   These models do not prove that the builds implement every transition.
3. [Vigil checks](../scripts/ci/vigil.sh) run when anything under
   [vigil](../vigil) or [spec/vigil](../spec/vigil) changes. The first is
   the tool, checked on its own. The second is our scenarios and recorded runs. They build the tool with Blood 0.0.19 and run
   its tests. Every scenario is then run against the outcome it states:
   small ones under every schedule, and those marked `sample` under a
   fixed set of seeds. The job fails if a deliberately broken variant passes.
   Vigil also checks [27 .NET clock trials](../tests/server/shutdown/reader_clock/README.md).
   The [20 stops and 20 controls](../tests/server/shutdown/vigil/README.md)
   cover C17, Blood, C# and native Rattle. The [scenario inventory](../spec/vigil/README.md#are-our-recordings-runs-of-their-scenarios)
   lists 448 framing recordings and 25 reuse recordings. Its [evidence table](../spec/vigil/)
   distinguishes checks against builds from model-only results.
4. [Soak recorder tests](../bench/soak/dashboard/) run every time. They
   fail when the soak workload changed without
   [a review](../bench/soak/dashboard/record.py), before the recorder
   stops publishing results.
5. [Moved text](../scripts/ci/control_text.py) comes last and builds
   nothing. Many checks in `verify.sh` copy a server or a model, replace
   one piece of its text and expect a test to fail. If a push rewrites
   that text, this step names the check to repair. It cannot tell whether
   the check still catches its mistake. Only running the check shows that.

The [selector](../scripts/ci/plan.py) compares with the last successful
push run. A newer push cancels an older one and includes its outstanding
changes. Missing or unreachable history in the 32-commit checkout selects
everything. A shared observer change selects all servers. Changes to the
listed budget implementations select both models as well as that server.
A change to one proof or model selects its own check, and a change under
`vigil` or `spec/vigil` selects the Vigil checks. Keep the workflow
paths and the selector in sync when moving files. Changes outside this
list still need the [full verification instructions](../CONTRIBUTING.md).

The SDK, Blood and Lean caches hold separate archives checked by digest.
On a provisioned checkout, select one language or model from the root.

```sh
source env.sh
python3 -B -m unittest scripts.ci.test_plan
scripts/ci/server.sh csharp
scripts/ci/server.sh blood
scripts/ci/server.sh rattle
python3 -B -m scripts.ci.admission lean
python3 -B -m scripts.ci.admission tlc
scripts/ci/vigil.sh
```

## Documentation links

[Documentation links](../.github/workflows/docs.yml) checks every tracked
Markdown file on each push to `main`, including pushes that only move or
delete a link target. Run the same checks from the repository root with
Python 3.12. Stage new files first so Git knows about them.

```sh
python3 -m venv ../scratch/docs
../scratch/docs/bin/python -m pip install --require-hashes -r scripts/docs/requirements.txt
../scratch/docs/bin/python -m unittest scripts.docs.test_links
../scratch/docs/bin/python -m scripts.docs.links
```

The [checker](../scripts/docs/links.py) reports the source file, line and
destination for broken local links and images. It checks Markdown headings,
explicit anchors, directory README anchors and line ranges such as `#L2-L5`.
It skips external URLs and files inside submodules. A line range can still
point to the wrong code after an edit. Review the cited text when moving it.

## Controls every night

[Checks of the checks](https://github.com/davidfowl/wirelab/actions/workflows/controls.yml)
runs at 01:41 UTC and by hand. A control breaks a server on purpose and
expects a test to notice. Four of the [six jobs](../.github/workflows/controls.yml)
build the servers and share the `evidence/` lines of `verify.sh`. The
other two run its remaining commands in order: models, proofs, replays
and server tests. A line added there runs here too. A failure does not stop
the rest, and the run page names it. The logs are kept for 14 days.

It is not a full `verify.sh`. The [runner](../scripts/ci/controls.py)
holds a table of what it leaves out, with the reason, and prints it on
every run. Most need the native Rattle compiler or its verdict. The
rest need CBMC, Frama-C or AnTT. Other Rattle programs are
[built with rustc](../scripts/ci/rattle-rustc.sh) and prove nothing about
the native build. The
[dashboard](https://github.com/davidfowl/wirelab/tree/soak-history#controls)
shows the latest result.

```sh
source env.sh
python3 -B -m scripts.ci.controls --list --part 1/4
python3 -B -m scripts.ci.controls --build --part 1/4
python3 -B -m scripts.ci.controls --build --rest --part 1/2
```

## Azure end-to-end tests

Use the [Azure runbook](../scripts/azure/) to run native verification on
one machine, rehearse C# rollback or drive load from a second VM. A manual
run defaults to checking inputs without creating Azure resources. The runbook
covers the one-time GitHub setup, spending controls and teardown checks.

## The whole verification in CI

[The whole verification](https://github.com/davidfowl/wirelab/actions/workflows/full-verify.yml)
is started by hand on `main` with a full commit ID. It uses three empty machines, because
everything together takes longer than the six hours that GitHub gives a job. Each runs
[the setup script](#toolchains) and then `verify.sh` for the native Rattle compiler, with the C proofs. The
scripts under `evidence/` that stand alone take most of the time, and [each of them runs on one machine](../scripts/ci/verify_part.py),
shared out by how long they took in an earlier run.
Everything else runs on all three. [A test](../scripts/ci/test_verify_part.py) checks that no command is left out.

A machine stops at its first failure, as `verify.sh` does. Choose `keep_going` to list every failure instead.
Only a run without it, on one commit and with all three parts green, counts as a pass. The logs have a time for each
command and are kept for 90 days. A commit from before the split has no list to divide and cannot run this way.

## A release candidate in CI

[Build a release candidate](https://github.com/davidfowl/wirelab/actions/workflows/release-build.yml)
is started by hand on `main` with a full commit ID. For each language it
[builds two fresh trees](../evidence/server_build/), compares them, runs the server suite on both
and keeps [both sets of outputs and reports](../evidence/server_build/#what-should-a-reviewer-download)
for 30 days after successful checks. Where the commit has a record, a
difference from it fails the job even if the archive is available.

## Benchmarks in CI

[Benchmark](https://github.com/davidfowl/wirelab/actions/workflows/benchmark.yml)
is started by hand on `main` and asks for one of four runs.

- **compare** measures [every server](../bench/scale/) on three hosted machines,
  five warm rounds and three just after launch on each. The run page then
  gives [the medians and the leads](../bench/scale/summary.py).
- **sendfile** measures only 64 KiB and 1 MiB on six machines, with nginx once more
  with `sendfile` off, to see what avoiding that copy is worth on each processor.
  It also measures C#, Blood and Rattle [replying from a file](../spec/CONNECTIONS.md#can-a-handler-reply-with-a-file).
- **profile** [compares native Rattle with a rustc build](../bench/scale/profile.py)
  using 3-byte and 1 MiB replies on the same machine.
- **soak** runs [mixed traffic](../bench/soak/hour.py) against one process for one,
  four or five hours, and prints the highest quiet memory in each quarter. Choose one of our servers, all three, or also [Kestrel and Go](../bench/soak/peers/). C# runs as we recommend publishing it, with Native AOT.

Hosted machines are shared and differ from each other. Do not compare their
requests per second with another run. Compare each server with nginx in the
same round on the same machine. The summary calls a server ahead only when
every round on every machine shows it. Each machine also records its processor
and how much CPU time its host took away.

`compare`, `sendfile` and `soak` use native Rattle. One job installs the
[published compiler](#reuse-the-rattle-compiler), checks the proofs, compares each
program with its verdict and hands the same files to every machine. Earlier runs
used rustc, and their results say so.

## Run the C17 server

On Linux, build the [C library and example](../src/c) with a C17 compiler,
libc with pthreads, and `ar`. From the repository root, run

```sh
src/c/build.sh app
src/c/bin/example 8080
```

In another terminal, use the [GET and echo commands](../README.md#build-an-application).
The [example](../src/c/app/example.c) gives the [handler](../src/c/handlers/echo.c)
to the shared epoll listener. Only the test fixture adds `/health`.
C17 has no client. The multi-language demo below covers C#, Blood and Rattle.

<a id="try-all-three-servers"></a>

## Run the three-server demo

The complete research harness assumes a provisioned Linux workspace.
The [toolchain notes](#toolchains) list the versions. The SDKs, external
source checkouts, CVE archive, Bazel build outputs and workspace activation
script are excluded from Git. The [C# quick start](../README.md#build-an-application) runs independently.
The full verification suite and the multi-language demo need the toolchains
and paths in [env.sh](../env.sh). Historical logs describe their own runs.

In this bootstrapped workspace, run `./demo.sh`. Use `./demo.sh --build`
to rebuild the native targets first. The [demo](../demo.sh) starts each server
on loopback, checks GET and POST with curl, and sends HEAD and a binary
chunked upload from all three clients. It checks the response bodies and
stops the listeners. [Recorded exchanges](../evidence/demo.log)

To keep one listener running in the foreground, choose one row. Stop with Ctrl+C.

| Implementation | Command | Address |
|---|---|---|
| .NET 11 C# | `./demo.sh serve csharp` | `127.0.0.1:18094` |
| Blood | `./demo.sh serve blood` | `127.0.0.1:18095` |
| Native Rattle | `./demo.sh serve rattle` | `127.0.0.1:18092` |

From a second shell with the C# listener running, try

```sh
curl --http1.1 -i http://127.0.0.1:18094/health
curl --http1.1 -i --data-binary 'hello world' http://127.0.0.1:18094/echo
```

The standalone fixtures implement a fixed set of routes. The [library examples](../examples)
show how applications supply their own handlers. See [release criteria](READINESS.md) for the outstanding work.

## Run a protocol fixture

Choose a build below and run it from the repository root. In a second terminal, use the matching port to send a request. Stop the server with Ctrl+C.

### C17 · port 18096

```sh
src/c/build.sh fixtures
src/c/bin/listener --direct 18096
```

Use the [portable C17 suite](../conformance/README.md#run-the-c17-server)
for the other profiles. Each selects its own adapter mode.

### C# · port 18094

Install the [pinned .NET 11 SDK](../global.json).

```sh
dotnet run --project src/csharp -c Release -- serve
```

### Blood · port 18095

Use [Blood](https://github.com/anomalyco/blood) 0.0.19 with Clang and LLD 19 on Linux.

```sh
(cd src/blood && blood build -o wire) && src/blood/wire serve
```

### Native Rattle · port 18092

Use Bazel 9.3.1 and the [pinned Rattle toolchain](#toolchains). The [Bazel module](../src/rattle/MODULE.bazel) expects the Rattle checkout at `../.tools/rattle` relative to this repository. The native build checks the [component libraries](../src/rattle).

```sh
(cd src/rattle && bazel build :wire) && src/rattle/bazel-bin/wire
```

### Rust compatibility build · port 18092

Use a Rust compiler with edition 2024 support. This builds the same [Rattle server sources](../src/rattle/src) with fallback modules and skips native proof checks. Both builds listen on the same port, so run one at a time.

```sh
rustc --edition=2024 -O -A dead_code src/rattle/src/main.rs -o src/rattle/compat && src/rattle/compat
```

### Send a request

Set `PORT` to the port above. Each server echoes `hello world`.

```sh
PORT=18092
curl --http1.1 --data-binary 'hello world' "http://127.0.0.1:$PORT/echo"
```

## Run the checks

Both verification modes run the [C17 host check](../src/c/preflight.sh)
before the longer suites. On Linux install a C17 compiler with pthreads,
epoll headers and the address, undefined behaviour and thread sanitizer
runtimes. Put [CBMC](https://github.com/diffblue/cbmc/releases/tag/cbmc-6.11.0)
and [Frama-C](https://www.frama-c.com/) with Eva on PATH. The workspace
installer does not provide these tools. The [reader checks](../src/c/README.md)
used GCC 14.2, CBMC 6.11.0 and Frama-C Manganese on x86-64.

On Debian 13 x86-64, the [local installer](../src/c/setup-proofs.py)
can supply both proof tools without changing the system. It needs
Python 3.11 or later, curl and dpkg-deb. It checks each download
against a pinned SHA-256 before unpacking it. Use a new directory
under an existing parent. Keep it in place for the OCaml search path.

```sh
source env.sh
python3 src/c/setup-proofs.py "$root/.tools/c-proofs"  # once
export PATH="$root/.tools/c-proofs/bin:$PATH"          # each shell
src/c/preflight.sh
src/c/prove.sh
```

If the tools are already available, run `source env.sh` and `src/c/preflight.sh`
to check the tools separately. A successful probe only establishes that
they start. The full suite regenerates the C tables, compares them with
the checked-in copy and runs the proofs and tests.

On a fresh workspace, populate the comparison package cache before the
long proof run. From the repository root with `env.sh` loaded, run

```sh
(cd comparison/blood-http && blood pkg fetch && blood check)
```

The fetch verifies the four dependencies in [the lockfile](../comparison/blood-http/package.lock).
A missing cache can surface as a failure to verify the HTTP package path
even after the policy checks pass.

Run the native suite in the provisioned workspace.

```sh
./verify.sh native
```

This verifies Lean, generates the policy, checks the compiled C# table, builds
Kestrel and Blood, builds the native Rattle target with Bazel, runs the
loopback suite and checks the [restricted regression profile](PROFILE.md).
It takes three to four hours on four CPUs. It needs Lean, CBMC and Frama-C for the
C proofs (Ubuntu's `cbmc` and `frama-c-base` work), IPv6 on loopback for the C
address test, and the network, because Bazel asks its registry even when
everything is built. Do not run the whole suite under `tools/netns.py`.
The native suite requires the pinned Rattle compiler. For a separate
rustc compatibility run, use `./verify.sh compat`. This skips native Rattle verification.
Both modes run the [AnTT checks](../evidence/check-antt.sh) and need the
AnTT executable from the [Rattle installer](#toolchains).

For individual services after a compatibility build, run one command per terminal.

```sh
source env.sh
dotnet comparison/kestrel/bin/Release/net11.0/Wire.dll
# or
comparison/blood-http/wire
# or, for Rust compatibility testing only
src/rattle/compat
```

Ports are 18090, 18091 and 18092 respectively. The live endpoints accept
GET/HEAD /health, POST /echo, GET /authority and OPTIONS *.
The authority endpoint reports the authority selected by the parser. The loopback
Kestrel configuration permits absolute-form to override Host per RFC 9112 §3.2.2.
The endpoint performs no forwarding or DNS lookup. It provides no host allowlist. Each executable accepts `probe PORT` as a
client. The test harness starts and stops its own instances. Stop manual
instances before running the harness.

## Code and trust boundary

- [C17](../src/c) uses a checked cursor and generated tables.
  [CBMC and Eva](../src/c/README.md#what-the-proof-establishes) check
  buffer bounds. The [socket checks](../src/c/tests/listener_checks.py)
  separately exercise deadlines, admission and connection reuse.
- [Kestrel](../comparison/kestrel/Program.cs) uses ASP.NET Core Http1 plus a 1.1 version check.
  The SocketsHttpHandler client requests exactly 1.1. [Blood](../comparison/blood-http/main.blood)
  uses the locked Blood http package over cleartext loopback. The package includes
  other protocols, but these endpoints do not enable them.
- [Rattle](../src/rattle/src/fixture_server.rs) uses the `.rs` dialect for sockets and [nine checked `.rt` component libraries](../evidence/NATIVE.md).
  [Message parsing](../src/rattle/src/message.rs) and [chunk extensions](../src/rattle/src/extensions.rs)
  operate on bytes. Eight workers accept connections. The streaming route
  forwards bounded blocks. Other routes buffer the payload only when needed and discard it otherwise. Some errors close without an HTTP error response.
- [Lean authority](../lean/Authority.lean) proves occurrence counting, routing precedence
  and properties of a separate origin key. [The target parsers](../spec/TARGETS.md)
  validate a subset of URI syntax. [Lean checks the C# selector](../lean/AuthorityIL.lean)
  against the routing model for ordinary origin and absolute requests. The
  [IPvFuture proof](../lean/LiteralIL.lean) checks the compiled lookup used
  inside brackets. [Port semantics](../lean/Port.lean) distinguish an empty
  URI port from a CONNECT destination. The routing model assumes classified
  fields and parsed targets.
  [Test provenance](../evidence/TESTS.md) distinguishes stack policy from RFC rules.
- [Lean policy](../lean/Policy.lean) defines 48 combinations of role, transfer
  coding and length classification. [Generation](../tools/generate.py) writes tables
  for all four languages. The C# executable enumerates the table and the
  suite compares every result with Lean. Kestrel and Blood perform their own
  parsing first. A post-parse consistency check cannot recover discarded
  fields. Raw field classification, compiler output and runtime behavior
  remain outside these proofs.
- [Lean chunks](../lean/Chunks.lean) proves a byte-level round trip for arbitrary
  lists of nonempty chunks and an arbitrary suffix with sufficient decoder
  fuel. It covers lowercase hexadecimal serialization, CRLF, the zero chunk
  and an empty trailer section. [TrailerBody](../lean/TrailerBody.lean) extends
  the round trip to ordered normalized field pairs and proves backward
  compatibility. [ExtendedBody](../lean/ExtendedBody.lean) adds validated extensions to the round trip.
  [Interop](../tests/interop.py) sends a Lean-generated binary fixture to each service.
- [Frame](../lean/Frame.lean) proves segmentation, terminal stability and fixed
  body boundaries for the original limited grammar. [Regression](../tests/regression.py)
  compares Lean, Blood and Dafny/C# on that grammar. Those claims do not
  extend to the live services.

## Compiled C# check

To check the exact library that served the conformance requests, follow the
[.NET rebuild experiment](../evidence/dotnet_build). It compares two clean
builds, exercises both and runs the EOF and error-writer proofs on the saved
assembly.

Run `./scripts/verify-cil.sh` to build the release assembly, extract the actual
method bytes, table field token and cell values via .NET reflection, and
check [selectorCorrect](../lean/Observed.lean) by kernel reduction. The proof
covers every declared input triple. The negative control changes the row
stride from 12 to 11 in a temporary copy and requires proof failure.

[Selector.lean](../lean/Selector.lean) models just the emitted instructions
for this method. It requires the expected static field token, three integer
arguments, non-overflowing arithmetic, an in-range signed 32-bit element
load and a final return. Unsupported shapes fail the check. The proof trusts
the reflection export, enum layout checks, table snapshot and its continued
immutability, and the correspondence of the small semantics with .NET.
It does not use LeanCIL, verify arbitrary CIL or prove the JIT correct.

The same command checks three [C# quota methods](../comparison/kestrel/Quota.cs) called
by Kestrel middleware. [Quota.lean](../lean/Quota.lean) models unsigned comparison,
checked addition and the load and return instructions in the release assembly.
It proves the exact cutoff and that an admitted request can safely debit one
unit. It connects the extracted methods to [Cycle.dispatch](../lean/Cycle.lean)
for arbitrary lists of requests. A separate build changes admission to allow
1,001 requests. Its own extracted bytes must fail the atLimit theorem.

The [1,000-request limit](../spec/CONNECTIONS.md#how-many-requests-may-a-connection-carry) is local policy. A quota may permit reuse even when
other HTTP conditions forbid it. The proof assumes serialized calls and
correct retrieval and storage of the per-connection counter. It does not
cover middleware control flow, stream cancellation, socket close or the JIT.
[The live pipeline check](../tests/framing/pipeline.py) observes the response prefix separately.

[Transfer coding evidence](../evidence/CODINGS.md) connects a fifth compiled
method to an independent specification over ordered tokens. It includes
negative controls and observed differences between the servers.

Two more methods implement digit classification and checked decimal arithmetic.
Run `python evidence/length-demo.py` after sourcing `env.sh` to reproduce the
[before-and-after experiment](../evidence/LENGTHS.md) on port 18090.

## Streaming

For C17, see the [producer and pull handler](../src/c/README.md#streaming),
[alternating upload and response callbacks](../src/c/README.md#replying-during-an-upload)
and [handoff checks](../src/c/README.md#upgrade-and-connect).

[The streaming contract](../spec/STREAMING.md) covers delivery, failure and reuse.
POST /stream returns a chunked response while the request is still arriving.
The C#, Blood and Rattle demo listeners handle both streamed and buffered routes on a single connection.
Stop any manual listeners first. From the repository root, build the fixtures
and select native Rattle for both the streaming and handoff checks.

```sh
source env.sh
./demo.sh --build
export RATTLE_EXE=src/rattle/bazel-bin/wire
python -m tests.direct_checks
python -m tests.streaming.handoff_checks
```

## Other tests

The C#, Blood and Rattle client and server fixtures support a private fixture/1 upgrade on
`/handoff` and CONNECT to the listener's own localhost authority.
[Handoff rules and proof boundaries](../spec/HANDOFF.md) describe the policy.
The [handoff checks](../tests/streaming/handoff_checks.py) above exercise a local echo.
After the switch these fixtures echo opaque bytes and never resume parsing HTTP.
[scripts/blood-tests.sh](../scripts/blood-tests.sh) extracts the exact locked Blood dependency
from the local package cache and runs upstream HTTP/1.1 tests, including
two upgrade detach tests. These exercise the library separately from
the running Blood service.

## Toolchains

The C# projects target `net11.0`. [global.json](../global.json) pins the SDK.
[scripts/setup-dotnet.sh](../scripts/setup-dotnet.sh) installs the verified Linux x64 archive
in the workspace. Run it once on a fresh workspace, then `source env.sh`.
The [11.0 release metadata](https://builds.dotnet.microsoft.com/dotnet/release-metadata/11.0/releases.json)
listed SDK 11.0.101 and ASP.NET Core 11.0.1 at the time of this build.
This uses the shipped runtime. The latest main-branch Kestrel tests are
source references, separate from runtime binaries.

[scripts/setup-toolchains.sh](../scripts/setup-toolchains.sh) installs the pinned Lean,
Dafny, Bazel, TLA+ and Blood releases and the SDK beside the checkout, checking each download
against a recorded SHA-256. Install Clang 19, LLD 19, rustup and Java first. Bazel also needs `ld.lld` in `/usr/bin`, from Ubuntu's `lld` package. Pass `--rattle` to
install Rattle and AnTT too.

See [env.sh](../env.sh) for workspace-local paths. Versions used here are Lean
4.19.0, Blood 0.0.19 with Clang/LLD 19, .NET SDK 11.0.101, Dafny 4.11.0,
Rust 1.100.1 for compatibility, Bazel 9.3.1 and anthropics/rattle
3237c1496bb7566637d2bacf51c67d8c984d4e56 in ../.tools/rattle.

### Reuse the Rattle compiler

On x86-64 Linux with AVX2, run [scripts/setup-rattle.sh](../scripts/setup-rattle.sh)
to install just these tools. Sibling checkouts share an installation. The
installer takes a workspace lock with `flock` and checks the upstream revision.
The compiler must match the [SHA-256 recorded by the source build](../evidence/rattle-bootstrap.log).

1. Reuse the installed compiler or a copy in `../scratch/downloads/rattle-<sha256>`.
2. Otherwise, request `rattle-linux-x86_64` from the WireLab GitHub release
   tagged `rattle-<full upstream commit>`. The installer checks the downloaded
   bytes before making them executable. A mismatch or failed transfer stops installation.
3. If the asset is absent (HTTP 404), bootstrap from the pinned source. This
   can take hours. The log is in `../scratch/bootstrap.log`. Avoid running
   upstream's bootstrap separately because it deletes intermediate stages.

Use `scripts/setup-rattle.sh --require-prebuilt` to exclude the long bootstrap.
Use `scripts/setup-rattle.sh --source` to skip the cache and release lookup
when the compiler is missing. Both verification modes also need the standalone
AnTT checker. The installer builds it locally from the pinned source when
missing, using upstream's nightly and musl target. A cached compiler supplies
no proof results. Continue to run the normal build and verification commands.

#### Prepare a compiler release

From a clean, trusted source bootstrap, run
`scripts/setup-rattle.sh --prepare-release ../scratch/rattle-assets` with
a new output directory. The command compares both final stages and the
installed executable with the compiler pin. It runs upstream's networked
notice collector with the original Cargo lockfile and prepares the compiler,
`notices.tar.gz` and `SHA256SUMS`. Review all three files and publish them
together under the printed tag as a toolchain prerelease. The command does
not publish anything. Keep the source checkout, caches, AnTT executable
and intermediate stages out of the release.

Run `python -B -m unittest scripts.test_setup_rattle` for offline installer checks.

See the [coverage matrix](COVERAGE.md) for remaining work.

## Present and audit the results

Open [When is a request finished?](../walkthrough.html) locally. Use the arrow keys,
change the two reads in the budget illustration, or toggle the failed-drain
transition. The page is an offline illustration. Run the [evidence commands](../evidence/README.md)
for the actual checks. See [upstream test sources](../evidence/TESTS.md),
[the advisory ledger](../evidence/CASES.md) and the [compatibility run](../evidence/compat.log).

The standalone AnTT checker must be available at the Rattle build's
`build/cargo/release/antt` path even in compatibility mode. Its [event model](../antt/src/Lib.antt)
does not depend on the native server. [Cycle](../lean/Cycle.lean) models both
sides of a persistent exchange, [Writes](../lean/Writes.lean) models application
writes and interruption, and [ChunkSafety](../lean/ChunkSafety.lean) states
necessary success conditions. [Ingress](../lean/Ingress.lean) models accounting and
drain errors. [Session](../lean/Connection.lean) models pending requests.

The [cycle tests](../tests/framing/cycle.py) drive 1,000 requests on a single connection and
check the final close. [Client fixtures](../tests/client/responses.py) reserve loopback port
18093 and run three write schedules. Each uses eight final responses across
three connections and separately checks four truncations per client.

[Three-actor TLA+ model, counterexamples and client replay](../tla/README.md)
