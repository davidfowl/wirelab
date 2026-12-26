# Does the C# library contain the test origin’s body modes?

[Issue #269](https://github.com/davidfowl/wirelab/issues/269) concerns
the code shipped to applications. Inspect both internal and public
metadata in the built library. Run from the repository root with .NET 11.

```sh
dotnet build src/csharp/Http11 -c Release
dotnet run -c Release --project tests/server/fixture_boundary -- \
  src/csharp/Http11/bin/Release/net11.0/Http11.dll
```

The [check](Program.cs) rejects types named `Fixture*`, the old
`ServerApplication.OpenBodyStreamAsync` and `ServerApplication.HandoffAsync`
hooks, and any `BodyHandling` enum other than `Buffer` and `Pull`.
It also accepts a build without that enum. The client has a separate
handoff method. This checks known metadata names. Renamed logic can
escape it. [Public handler tests](../../library/) check wire behavior.

## Negative control

Build the [previous library](https://github.com/davidfowl/wirelab/commit/5797e8e3)
separately. The final command should exit 1 and report the old enum and
both server hooks. A failed build is inconclusive.

```sh
before=$(mktemp -d)
git archive 5797e8e3 src/csharp | tar -x -C "$before"
dotnet build "$before/src/csharp/Http11" -c Release
dotnet run -c Release --project tests/server/fixture_boundary -- \
  "$before/src/csharp/Http11/bin/Release/net11.0/Http11.dll"
```

## What moved?

[The fixture](../../../src/csharp/FixtureApplication.cs) still knows its
resources and validators. [The listener](../../../src/csharp/Server.cs)
has two choices for request data. It buffers the body or lets a handler
pull from the decoder. The following tests still exercise the cases
that used to have dedicated listener branches.

| Old choice | Current path | Check |
| --- | --- | --- |
| Handoff | A buffered handler accepts the switch and echoes through `ServerHandoff`. | [Switch eligibility and read-ahead](../../streaming/handoff_checks.py) |
| Stream | A streaming handler returns `HttpResponse.Duplex`. The writer can issue the first chunk while the client withholds the rest. | [Truncation before and after commitment](../../streaming/stream_boundary_checks.py) |
| Drain | The fixture calls `HttpRequestBody.DrainAsync` before writing its own headers. | [Ignored body and pipelined successor](../../server/drain_checks.py) |
| EarlyFinal | For a failed precondition the fixture withholds Continue and closes after its final reply. Public handlers are called after admission. | [Conditional replies](../../server/condition_checks.py) and [public endpoint refusals](../../library/csharp/EndpointChecks.cs) |

Run the public gate and the focused standalone cases from the root
after loading the pinned environment with `source env.sh`.

```sh
scripts/ci/server.sh csharp
checks=tests/library/csharp/bin/Release/net11.0/Checks.dll
dotnet "$checks" field-names
python -B conformance/request_body.py -- dotnet "$checks" --request-body
python -B conformance/server_handoff.py -- dotnet "$checks" --server-handoff
dotnet build src/csharp -c Release
python -B - <<'PY'
from tests.direct_checks import CS, check, server
from tests.server import condition_checks, drain_checks, method_checks, range_checks
from tests.streaming import handoff_checks, stream_boundary_checks
check(CS, 18094)
with server(CS, 18094):
    for suite in (condition_checks, drain_checks, method_checks, range_checks, stream_boundary_checks):
        suite.check(18094)
    handoff_checks.request_cases(18094)
PY
```

[The error-write reader](../../../verification/error_writer/) follows
both synchronous completion and resumption after an asynchronous write.
[The handoff controls](../../../evidence/check-server-handoff.py)
show the limit of checking the eligibility decision alone. Removing
the flush preserved the decision's compiled instructions. The transport
test caught a callback that started before the switch response flushed.

```sh
dotnet build verification/inspect -c Release
python -B evidence/check-error-writer.py
python -B evidence/check-request-deadline.py
python -B evidence/check-conditions.py
python -B evidence/check-server-handoff.py
bash verification/prove.sh
```

## What reproduced on .NET SDK 11.0.101?

Reviewer `fixture_check` built [5797e8e3](https://github.com/davidfowl/wirelab/commit/5797e8e3)
and [1616ab2c](https://github.com/davidfowl/wirelab/commit/1616ab2c)
from separate archives. Only the earlier library failed the metadata
test. The 39 exported types and 536 reflected entries matched, including
declared public signatures, parameter names and defaults. The reference
assembly bytes differed. The CIL for `Wire.Session.MoveNext` shrank
from 5,232 to 4,484 bytes. This measures method size. Runtime speed and
allocation costs need their own measurements.

Reviewer `fixture_routes` rebuilt the standalone program at 1616ab2c.
Its SHA-256 matched the original build and all six focused suites above
passed, including 66 completed uploads followed by a successor and
66 interruptions without a terminal chunk. These checks used separate
source trees on the same host with a shared SDK cache. They leave
independent machine builds and full behavioral equivalence open.
