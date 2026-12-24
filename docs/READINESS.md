# Release evidence by implementation

[What if a server refuses an upload after granting it?](../evidence/STREAMING-REFUSAL.md) All three clients now monitor for refusal while streaming. Lean proves a separate property about incomplete chunked messages with trailers.

[How Lean compares Rattle contracts, Blood LLVM output and C# bytecode](../evidence/BLOOD-IR.md) covers request framing across repeated field lines. Tokenization and socket behavior remain separate obligations.

[Direct targets](../src/README.md) own the protocol. Kestrel, HttpClient and the Blood HTTP package are separate comparison paths.

The specification and three independently usable HTTP/1.1 implementations
are required deliverables. None is ready for a production deployment.
Each language needs a native client, a native server and an auditable link
between the implementation and the [protocol obligations](COVERAGE.md).

| Area | Direct C# | Direct Blood | Rattle |
|---|---|---|---|
| Build | .NET 11 console SDK, Release | Native, no HTTP dependency | [Compiler stages 4 and 5 match](../evidence/rattle-bootstrap.log). [Native build and loopback results](../evidence/NATIVE.md) |
| Server | TCP 18094, staged and streamed echo, handoffs | TCP 18095, staged and streamed echo, handoffs | TCP 18092, staged and streamed echo, handoffs |
| Client | Custom loopback requests, chunked POST, streaming download, byte ranges, HEAD/GET pipelines, handoffs | Custom loopback requests, chunked POST, streaming download, byte ranges, HEAD/GET pipelines, handoffs | Custom loopback requests, chunked POST, streaming download, byte ranges, HEAD/GET pipelines, handoffs |
| Verification | Direct CIL checks including [interim close](../evidence/EXPECT.md#when-continue-means-stop), [pipeline correlation](../evidence/OUTSTANDING.md#before-the-client-reports-failure), [Upgrade](../spec/HANDOFF.md#offers-and-selections), [IPvFuture](../spec/TARGETS.md), [partial response delivery](../spec/DELIVERY.md), [range](../spec/RANGES.md) and [date decisions](../spec/VALIDATORS.md) plus [ordinary response](../evidence/SWITCHES.md), [101 selection](../spec/HANDOFF.md#offers-and-selections), [upload](../evidence/CALLER.md), [CONNECT](../spec/TARGETS.md#compiled-ordering) and [entity-tag](../spec/CONDITIONS.md) caller checks under restricted semantics | [Three LLVM decision functions](../evidence/BLOOD-IR.md) and native tests | [Eight native component libraries](../evidence/NATIVE.md) and separate AnTT models. Full protocol refinement open |
| [Public library listeners](../spec/CONNECTIONS.md) | 128 asynchronous connection slots by default | 8 scoped tasks by default | 8 blocking workers by default |
| Standalone fixture listeners | Four asynchronous workers with phase deadlines | Four workers, nonblocking socket operations, absolute deadlines | Eight blocking workers, [head and body read deadlines](../spec/TEARDOWN.md), per-operation write timeouts |
| Principal integration work | Broader target and response grammar, handoff cancellation, proof of IO loop | General client, origin keys and transfer decoders, proof of wire code | Full proof links, bounded overall deadlines and cancellation |

All three direct clients and servers now expose separate ordered trailers
in the [loopback fixture](../spec/TRAILERS.md). The sender only generates
the fixture's X-Trace field after checking repeated TE lists and weights.
Additional transfer coding selection, application integration,
and the proof that each raw reader implements the model remain open.

The public handler APIs buffer bodies. All three passed the [independent progress and recovery tests](../spec/CONNECTIONS.md). The standalone fixture counts describe different entry points. Neither result establishes sustained service at capacity.

## Release criteria still open for each implementation

* Measure aggregate memory, CPU and tail latency under mixed concurrency. Check progress with competing waiters, bounded admission under overload and shutdown while handlers and socket I/O are pending.

* Finish the client and server API, including streamed upload and download,
  cancellation, exact message completion, correlated interim responses,
  explicit close, upgrade and CONNECT ownership. Exercise actual native
  binaries for every implementation pairing and every required mode.
* Close each applicable [RFC matrix](COVERAGE.md) row. Document permitted
  alternatives and local resource policies. Require raw parser, serializer,
  error and recovery evidence on the shipped build, including deterministic
  split schedules and independent negative controls.
* Establish service-level limits for the intended deployment. Measure
  memory, CPU, descriptors and latency under representative concurrency,
  cancellation, backpressure and connection churn. Demonstrate bounded
  queues, deadlines, overload behavior, graceful drain, restart and recovery.
* Pin and reproduce native toolchains and dependencies on clean machines.
  Review trust assumptions, dependency support, diagnostics, metrics,
  deployment configuration and rollback. Independent review must evaluate
  the implementation and the spec together. Publish unresolved risks.

An observed successful exchange during two stalled uploads demonstrates
isolation only at that concurrency. A finite worker count alone cannot
prevent starvation. A successful compatibility run cannot qualify a native
Rattle release. Loopback fixtures are kept local throughout development.

## Native Rattle evidence boundary

The pinned [bootstrap script](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/bootstrap.sh) distinguishes five compiler stages after building AnTT. Stage 1 has no prover. Later stages build the complete compiler, then compare the last two builds byte for byte. That reproducibility check alone cannot prove the final compiler correct. The script also isolates the AnTT cache because a cached elaboration is trusted. Our [standalone model checks](../evidence/check-antt.sh) pass `--no-cache`. Their success says nothing about whether the Rattle network program compiles or refines the model. Native compilation, live native runs and a refinement argument are separate release requirements.

### What Bazel will build

Run `source env.sh` and `python evidence/check-rattle-plan.py --control`.
The [action graph audit](../evidence/check-rattle-plan.py) asks Bazel for the
configured inputs and outputs of the local wire target. It checks that the native build excludes compatibility files for grant, lines and chain, enables the contracts
feature and supplies all five libraries’ contracts to the theorem action. It checks
that each typed library reaches the verdict, the verdict
action consumes its output, and the publish action uses that verdict.
It rejects extra axiom, trial and unproved flags on the two proof actions.
An isolated project with the proof setting disabled must fail this audit.
The [result](../evidence/rattle-plan.log) describes a plan. Bazel executes no
compiler actions during the query.

The pinned [Rattle rules](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/bazel/proofs.bzl#L209-L222)
use `--untracked` for the crate theorem, relying on Bazel for dependency
tracking. Copying individual theorem files would lose this assurance.
The native gate also compares the published executable to the verdict
artifact before running the wire suite and logs the compiler and program
digests. Even a successful native verdict will require reading the
program's actual contracts. The pinned [standard library](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/README.md#L119)
places sockets in unconfined code. A default safety verdict cannot
establish the required HTTP trace at the network boundary.

## Which revision did we test?

The [completed native suite](../evidence/release-native.log) used the previous
C# executable whose digest begins with 413f6539. Some test and proof
sources changed while that run was active. The request-head EOF policy
changed in the subsequent local test build. The [focused replay](../evidence/current-head.log)
uses the revised executable whose digest begins with cac5f0ad. Its
[caller controls](../evidence/head-eof-proof.log) are separate evidence.
The [Rattle replay](../evidence/rattle-repeat.log) uses shared dependencies
and two clean application roots on the same host.

[Build history changes the Blood executable](../evidence/REQUEST-FIELDS.md#why-two-blood-hashes). Both variants passed the request matrix. Their semantic equivalence remains unproved.

## Which builds ran which tests?

The [full baseline](../evidence/native-current.log) checked matching
[source inputs](../evidence/native-current.inputs) before and after the run.
It predates the single-request client. The [client integration](../evidence/request-integrated.log)
then passed the nine pairings. The [duplex revision](../evidence/duplex-native.log)
adds early-error reception during fixed-length uploads. It passed the
focused tests and the nine pairings. The [scope of the proof](../evidence/DUPLEX.md)
excludes socket scheduling and the streaming upload commands.
