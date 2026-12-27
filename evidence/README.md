# How strong is the evidence?

[How Lean compares Rattle contracts, Blood LLVM output and C# bytecode](BLOOD-IR.md) covers request framing across repeated field lines. Tokenization and socket behavior remain separate obligations.

[Open the interactive walkthrough](../walkthrough.html) • [24 CVE records](CASES.md) • [Upstream tests and generalized properties](TESTS.md) • [Full goal matrix](../docs/COVERAGE.md)

[Caddy review and advisory index](CADDY.md) separates upstream inventory from cases with implementation evidence.

## What carries over to C17?

The [reader](../src/c/README.md#what-the-proof-establishes) uses Lean-generated
tables. The C checks compare consumption and decisions against Lean and
check memory bounds with CBMC and Eva. The [server matrix](../docs/COVERAGE.md#c17-server-evidence)
separates those claims from socket behavior. The C runner exercised 130
requests for 11 published records. Its [30 distinct altered builds](MUTATION.md#c17-quoted-commas-and-target-decisions)
also cover functional requirements outside those records. Neither count
establishes coverage of the full CVE index.

## Screening protocol

[inventory.py](inventory.py) reads the CVE Program baseline whose URL and SHA-256 digest are pinned in [inventory.json](inventory.json). The archive label is 2026-12-23 UTC. Run `python evidence/inventory.py ../scratch/cves.zip` from http11. The script checks the archive digest, keeps PUBLISHED records, checks unique IDs, then applies six case-insensitive signal groups to the CNA title, English descriptions and problem types. It never uses exploit details as a test oracle.

The scan found 1,306 distinct [candidates](candidates.csv) in 433,205 published records. Signals overlap. They include 594 framing matches, 451 smuggling matches, 363 CWE-444 matches, 362 splitting matches, 99 byte-range matches and 26 desynchronization matches. The original five signals found 1,209 candidates. The [range study](RANGE-BUDGET.md) added 97 candidates to that set. Two more records matched both existing and new signals. 

The [handoff study](SWITCHES.md) added 96 candidates. The two screens
together cover 1,402 unique candidates. The [timeout screen](../spec/TEARDOWN.md#screening-for-missing-requirements)
adds 72. The [interim screen](INTERIM.md) adds 16. Of 1,490 unique candidates, 24 have ledger entries and 1,466
have no ledger entry.

This is a triage index. It includes clients, proxies, non-HTTP/1.1 products and unrelated matches. Missing English text, absent CWE tags and different vocabulary can hide relevant records. The CVE Program alone cannot enumerate every public server or undisclosed defect.

The selected cases reflect prior interest. No incidence rate, prevention rate, recall estimate or reduction in CVEs follows from these counts. A full review requires a pinned product and version inventory, vendor errata and patches, disposition for every candidate, independent checking for missed cases, and review of shared dependencies.

## Reproducible live demonstration

Run `source env.sh` from the repository root first.

1. Run `python evidence/control.py`. Lean accepts the original and rejects ten temporary changes. An eight-byte budget with costs five and four is an example of the missing-debit failure. A cost of exactly eight distinguishes the strict comparison from the contract. In a third change an error marks draining successful. Two more substitute Host for absolute authority and allow non-OPTIONS asterisk targets. Three more retain a conflicting Host, undercharge a section terminator and omit a field debit. Two [trailer controls](../spec/TRAILERS.md) reverse the fields or expose them before the LF.
2. Run `./evidence/check-antt.sh`. The standalone event model uses Rattle's AnTT checker. Compare valid trailer completion with EOF. A second control accepts a duplicate Host. A third fails to debit the connection budget across batches. Two others ignore repeated chunked or conflicting lengths. Each mutation must break its named theorem. No native Rattle program proof follows from checking these events.
3. Run `./scripts/verify-cil.sh`. The selector proof uses compiled bytes from the local C# assembly and the observed field snapshot. A temporary stride change invalidates the proof. The quota check also rebuilds a modified C# project and requires Lean to reject its 101-request cutoff. The length checks also change a digit bound and a decimal multiplier in extracted code. Reflection, model correspondence, the CIL runtime, JIT and transport are trusted.
4. Run `./verify.sh compat` for the full local compatibility suite. The origin emits one, seven or 4096 bytes per write. TCP may coalesce those writes. Only proofs quantify over arbitrary segmentations in the specified models.
5. Run `./verify.sh` for the [native gate](NATIVE.md) after compiler bootstrap. Rust compatibility evidence is explicitly insufficient for this gate.

### A caller that skips a proven check

Run `bash verification/prove.sh` for the [C# caller experiment](CALLER.md).
The test compares three incorrect builds with an original release
and checks where the proof fails for each one. It uses port 18094.

## What would justify a production claim?

Require independent review of the wire grammar and recovery policy, implementations linked to those proofs, proven or tested limits before allocation and on CPU time, supported patched toolchains, controlled deployment topology, load and cancellation tests, observability and operational rollback. Track assumptions about upstream proxies and transformations. Recheck every proof on the actual release artifacts.

To test the hypothesis about defect prevention, preregister a separate held-out set of historical fixes. Have reviewers classify the underlying failures blind to checker results. Apply the unchanged predicates to corresponding pre-fix and post-fix code or faithful isolated models. Track detected violations, missed defects, false alarms, review effort and out-of-scope cases. Mutations designed alongside proofs are useful demonstrations but cannot substitute for independent evaluation.

### Which Blood program did we check?

[Two builds of the Early Hints server](blood_build/README.md) exported the same 46 LLVM modules but produced different executables. A Lean check on those exports alone could never tell us which binary handled the requests.

The pinned Blood 0.0.19 compiler explains why command order matters. This is source review alongside our own build experiment. We did not run the compiler's upstream tests.

1. A [first executable build](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/compiler/drive/session/execute.blood#L473-L495) can create a private history. After `check` or `lint` a build can [borrow the workspace history](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/compiler/drive/session/execute.blood#L525-L547). A usable private history takes precedence on later ordinary builds.
2. The histories [use different writers](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/compiler/query/schema.blood#L142-L143). The [store allocates definition IDs](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/compiler/store_v2/disk/admit.blood#L343-L350) using the writer and a counter. The [specialization key](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/compiler/link/instances.blood#L22-L46) includes definitions. The compiler [passes the instance ID](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/compiler/query/close.blood#L257-L260) into [specialized names](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/compiler/query/close.blood#L185-L203). A separate pair of builds with symbols exposed different suffixes on `wire.send_hints`.
3. The [LLVM export](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/compiler/drive/qv2/artifacts.blood#L809-L827) emits text through a separate path. We compare the exports and executables independently and exercise every binary on loopback. The link through optimization and native code generation remains open.

## Presentation checks

Run `node evidence/check-walkthrough.cjs` with Playwright and Chromium
installed. It checks navigation, controls and horizontal fit at desktop and
mobile widths. Slide six illustrates the two builds reproduced by
`./scripts/verify-cil.sh`. The [quota log](quota.log) includes the serialPrefix
proof, which models stopping on the last permitted response. The
[compatibility log](compat.log) includes the independent socket checks.

[Tests by CVE](CVE-TESTS.md) · [Case index](case-index.json) · [Delimiter evidence](LINES.md) · [Unused-body tests](DRAIN.md)

### An authority check that preserved the wrong result

After the direct builds, run `python -m tests.server.literal_checks`,
`python evidence/check-literal.py`, `bash evidence/check-port.sh` and
`python evidence/check-tunnel-order.py`. The [evidence](literal.log)
covers the grammar, a changed transition and two orders for CONNECT
authorization. The [full standalone AnTT run](antt-authority.log) includes
the empty-port control. See [the compiled caller](../spec/TARGETS.md#compiled-ordering)
for the remaining assumptions. The [Rattle action graph](../docs/READINESS.md#what-bazel-will-build)
is a separate configuration check.

The [full compatibility run](compat.log) used a clean copy at the
CONNECT and IPvFuture milestone. All 345 files in its [source manifest](compat-source.sha256)
matched their original digests after the run. The manifest is for that
snapshot. It predates Upgrade negotiation and the supplemental CVE screen.

### A switch needs both intent and agreement

[Upgrade results](upgrade.log) cover layer selection and the exact
suffix model. The [status and intent study](SWITCHES.md) ties two more
public records to the [compiled decisions and controls](intent.log).
The [second screening log](switch-screen.log) counts the union by CVE ID.
The walkthrough derives its expected counts independently from the two
candidate files and the case index.

### A fresh verification directory

Run `bash evidence/verify-snapshot.sh stage` to copy the inputs into a
new sibling directory, record digests and check the two CVE indexes.
Historical evidence logs are inputs to the case index. This excludes
generated executables and build caches. Use `compat` or `native` in
place of `stage` to also run the suite there and recheck all input
digests on success. The wrapper serializes full runs started through
it. Standalone tests that use port 18093 should be run separately.
Shared compilers and tool caches remain outside the source manifest.

The [Upgrade snapshot run](upgrade-suite.log) completed in compatibility
mode. The first staging command omitted archived logs needed by the case
index. We [restored those 69 inputs](upgrade-input-logs.sha256) from the
preceding snapshot and resumed at the failed index check. All [357 source
inputs](upgrade-source.sha256) retained their digests. This run predates
the subsequent request correlation and informational close changes.

See [request correlation](OUTSTANDING.md#before-the-client-reports-failure)
and [closing informational responses](EXPECT.md#when-continue-means-stop)
for the subsequent targeted builds, proofs and controls. The [walkthrough
log](walkthrough.log) covers navigation and interactive decisions.

The [upload quota](EXPECT.md#the-last-slot) and [chunk stream](../spec/STREAMING.md#every-cut)
studies have separate [grant](grant.log) and [EOF](chunk-stream.log) logs.
The latter covers byte traces, sockets, Lean, the AnTT library and the
specific changed EOF rule. It does not record a full native Rattle build.
The cut positions on page 36 are checked against the emitted Lean trace
by `python -m tests.streaming.chunk_stream_checks`. The independent page test checks that
the controls expose the recorded observations.

## Frozen runs and focused checks

The [correlation run](correlation-suite.log) and [budget run](budget-suite.log)
finished with their [464 inputs](correlation-source.sha256) and
[470 inputs](budget-source.sha256) unchanged. Each includes the Rust
compatibility executable. The manifests identify those earlier revisions.
For the later chunk extension work, consult the [focused checks](extensions.log)
and [grammar study](../spec/EXTENSIONS.md). The separate
[native Rattle log](native-grant.log) checks the total upload decision
with two failing controls. Its scope is [documented here](EXPECT.md#native-upload-decision).

The next [frozen suite](chunk-suite.log) stopped when a peer closed
before the fixture could half-close the socket. We [resumed](chunk-resume.log)
at tests/framing/section_checks.py and verified every [original input](chunk-source.sha256)
afterward. This was an interrupted compatibility run. The live fixture now
tolerates ENOTCONN on that half-close and still checks the client result.
