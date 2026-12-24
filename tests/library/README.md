# Application boundary tests

Build the [examples](../../examples) in Release mode for C#, as hello for Blood and with the :hello target for Rattle. Stop any manually started listeners. From the repository root run

```sh
dotnet build examples/csharp -c Release
(cd examples/blood && blood build -o hello)
(cd src/rattle && bazel build :hello)
python -m tests.library.consumers
```

Pass csharp, blood or rattle to select a subset. BLOOD_EXAMPLE and RATTLE_EXAMPLE override executable paths. The runner starts and stops each listener on loopback.

[consumers.py](consumers.py) checks HEAD with a successor, 100 Continue, binary echo, trailers, routing, closure and premature EOF. It splits a fixed-length request at every byte offset into two writes. TCP can combine the writes. The check observes responses and their boundaries, without assuming the server made two reads.

## Handler errors and configured limits

The [handler tests](handlers.py) use test applications in [C#](csharp/Program.cs), [Blood](blood/main.blood) and [native Rattle](../../src/rattle/checks/handler.rs). Each listener accepts two requests per connection with a three-byte body limit.

```sh
source env.sh
dotnet build tests/library/csharp -c Release
(cd tests/library/blood && blood check && blood lint && blood build -o checks)
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
python -m tests.library.handlers
```

For every status from 100 through 600, the application returns either zero or three bytes to GET and HEAD. A successor in the same write must produce a complete second response after accepted output. Rejected output must produce a single empty 500 and close. [The writer contract](../../spec/OUTBOUND.md) explains the choices. Separate checks exercise custom framing fields, a newline in a value, the body limit before 100 Continue and connection quota.

The compatibility path uses rustc without the native contract.

```sh
out=$(mktemp -d)
rustc --edition=2024 -A dead_code --crate-name http11 --crate-type=lib src/rattle/src/lib.rs -o "$out/libhttp11.rlib"
rustc --edition=2024 src/rattle/checks/handler.rs --extern http11="$out/libhttp11.rlib" -o "$out/rust"
RUST_CHECKS="$out/rust" python -m tests.library.handlers rust
```

## Response field limits

Build the three handler test programs above. The [budget tests](response_limits.py) check 288 cases per language. The test handler at `/budget/{status}` uses `X-Count` to request repeated short fields and each `X-Pad` to request a single field of a given value length. The [worked example](../../spec/SECTIONS.md#how-many-fields-can-a-handler-return) shows how this fills the section without exceeding the request limit.

```sh
python -m tests.library.response_limits
```

For the cross-language replay, also [build the native protocol fixtures](../../comparison/boundary#reproduce-the-run). The test takes eight successful GET and HEAD pipelines per writer at exactly 100 fields and 65,536 bytes. It replays their unmodified response bytes to all three clients on port 18093. The requests use the same methods and the clients’ numbered test targets.

```sh
python -m tests.library.response_limits --replay-clients
```

The [field tests](response_fields.py) vary the name and value lengths independently. `/pair/8190/0000` asks for an 8,190-byte name and an empty value. The comparison includes the space after the colon. `/name/...` exercises three spellings of each reserved name and an allowed neighbor prefixed with `X-`. The short run has 108 cases per writer. The full run has 8,285, including [every allocation at the exact limit](../../spec/RESPONSE-FIELDS.md#how-many-bytes-fit). Every accepted response must leave an intact successor. Rejection requires one empty 500 and EOF.

```sh
python -m tests.library.response_fields
python -m tests.library.response_fields --all-splits
```

## Optional response trailers

Use the handler test programs above. The [trailer checks](response_trailers.py) ask for empty and nonempty content with different TE and Connection fields. Every final status from 200 to 599 appears. The checks also vary the total length of declared names, field counts, trailer bytes and chunk sizes. See [the wire examples](../../spec/RESPONSE-TRAILERS.md#when-does-a-handler-send-trailers).

```sh
python -m tests.library.response_trailers
```

Expect 424 chunked responses, 14 fixed-length or bodyless responses and 22 refusals per library. Each accepted pipeline must leave the next response intact. Each refusal must yield one empty 500 and close, including when the peer omitted the TE offer.

## Follow the examples in the specification

[boundaries.py](boundaries.py) runs the [illustrated chunk and trailer example](../../spec). [deadlines.py](deadlines.py) checks that progress midway through a header or body does not restart its clock. Both commands accept a subset of the same language names as consumers.py.

```sh
python -m tests.library.boundaries
python -m tests.library.deadlines
```
