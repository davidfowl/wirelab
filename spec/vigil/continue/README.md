# Did the client wait for the whole 100 Continue?

An echo can be right even when the upload starts too soon. A client that
reads just `HTTP/1.1 100 Continue\r\n` still has to read the fields and
the empty line. It could send the body first, read the remaining line
later and get the same bytes back.

The [paired probe](../../../conformance/continue_pipeline.py) withholds
all content until the complete interim response. This is a choice for
an accepted, nonempty POST. [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1)
also allows a client to stop waiting and a server to send a final refusal.

## What can we see from the client?

```text
              client                                  echo server
head          POST /echo, Expect, end of fields  ─────────►
grant         read 100 through the empty line    ◄─────────
body          first write with encoded content   ─────────►
              rest of body and GET /health       ─────────►
echo          verify 200 and exact bytes a 00 b  ◄─────────
              verify successor and EOF           ◄─────────
```

[The recorder](record.py) observes successful writes and bytes consumed
by the reader. In a single write, head and content follow byte order.
An application write can span several reads or share a read with another
write. Each mark gets a distinct ordinal tick so Vigil cannot group
a premature write with the grant. Ticks measure order only.

The [order scenario](../continue_order.vigil) requires exactly one grant
between the head and first content for waiting clients. A request
without Expect selects a separate scenario that permits no grant.
The [archive check](../check.py) derives the required scenario from
the schedule independently of the marks. Otherwise a missing grant
could pass as a no-Expect control.

The probe validates the exact body, the next response on the same
connection and EOF before publishing an exchange. The fixture must
return 200 and `ok\n` on the successor. The example must return 404
and `Not found`. Vigil trusts these byte checks and the recorder. It
cannot see TCP arrival times, worker ownership or the server's internal
deadline. The [timed model](../../../vigil/models/continue.vigil)
checks those waiting policies separately.

## Which schedules passed?

[288 recordings](runs.trace) from Linux x86-64 at
[e6a45752](https://github.com/davidfowl/wirelab/commit/e6a45752663516defce2891604807282fecc375d).
Each of C#, Blood and native Rattle ran the fixture and example.

| Encoding | Content on wire | Waiting per program | Without Expect per program |
| --- | ---: | ---: | ---: |
| Content-Length | 3 bytes | 4 cuts | 4 cuts + one single write |
| Chunked | 18 bytes | 19 cuts | 19 cuts + one single write |

Each cut ranges from zero through the end of the encoded content.
The 138 waiting and 150 control recordings passed. Among all 180
permutations of one head, body and echo with zero to two grants
across both scenarios, only the two intended orders passed.

[Lean](../../../lean/Expect.lean) proves when the modeled policy
authorizes an upload and that it releases at most once. It assumes
parsed events. The [TLA+ check](../../../tla/ContinuePipeline.md)
exercised 1,090 distinct states with reliable FIFO delivery and weak
fairness. The partial-response control broke `Granted`. Omitting just
that invariant let the control pass in 1,606 states. The waiting
control deadlocked. Neither result proves all executions of a binary.

## Reproduce

Use the [project toolchains](../../../docs/guide.md). The recorded
build used .NET SDK 11.0.101 and Blood 0.0.19. For native Rattle the
runner replayed audited Bazel actions for wire, http11 and hello with
the pinned compiler and unchanged cached dependencies. Both executables
matched their verdicts. The ordinary Bazel build is shown below.

```bash
set -e
source env.sh
bash scripts/ci/vigil.sh
python -B -m unittest spec.vigil.continue.test_record conformance.test_continue_pipeline
vigil/bin/vigil mutants spec/vigil/continue_order.vigil
dotnet build src/csharp/Direct.csproj -c Release
dotnet build examples/csharp -c Release
(cd src/blood && blood build -o wire)
(cd examples/blood && blood build -o hello)
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :wire :hello)
export RATTLE_EXE=src/rattle/bazel-bin/wire RATTLE_EXAMPLE=src/rattle/bazel-bin/hello
out=$(mktemp -d)
python tools/netns.py python -B -m tests.library.separation
python tools/netns.py python -B -m spec.vigil.continue.record "$out/runs.trace"
cmp "$out/runs.trace" spec/vigil/continue/runs.trace
vigil/bin/vigil judge spec/vigil/continue_order.vigil "$out/runs.trace" --unit ms
```

This host denied network namespaces. We used the [locked loopback
fallback](../../../CONTRIBUTING.md#server-checks-before-pushing)
for both commands. The [recorder controls](test_record.py) include
both a one-write Expect request and a client that releases the body
after reading only the status line. Both get the right echo with the
wrong order.
