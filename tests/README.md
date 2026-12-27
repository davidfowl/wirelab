# HTTP/1.1 tests

For a new implementation, start with the [standalone wire profiles](../conformance). They use a local process adapter and a versioned JSON file. The rest of this directory targets this project's builds.

For C17, start with the [two-request example](../spec/README.md#try-the-same-request-on-c17).
The [C17 test guide](../src/c/README.md#current-evidence) covers the
reader proofs, sanitizers, shared socket tests and portable server profiles.

Run the [library tests](library) to exercise standalone applications across languages.

Run tests as Python modules from the repository root. The [verification script](../verify.sh) builds the binaries and runs the suites in order. Individual checks assume those binaries already exist.

```sh
source env.sh
export RATTLE_EXE=src/rattle/bazel-bin/wire
python -m tests.reset_checks
python -m tests.client.client_pipeline
python -m tests.server.method_checks
```

Stop any demo listeners first. The fixtures start their own clients and servers on loopback.

| Directory | Scope |
| --- | --- |
| [client](client) | Scripted origins, response handling, pipelining, uploads and retries |
| [server](server) | Requests, methods, conditions, ranges, deadlines and limits |
| [framing](framing) | Lines, fields, message lengths, transfer codings and trailers |
| [streaming](streaming) | Incremental reads and writes, interruptions and protocol handoffs |
| [models](models) | Replays of scenarios from the [TLA+ models](../tla) |

[Interop](interop.py) manages the shared listeners. [Direct checks](direct_checks.py) target the three standalone servers. [Reset Content](reset_checks.py) exercises both ends of an exchange. [Regression](regression.py) compares the original restricted grammar with Lean.
