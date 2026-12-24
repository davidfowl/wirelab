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

The [handler tests](handlers.py) use test-only applications. The Rust build exercises the Rattle library's compatibility path. The native example above is checked separately.

```sh
out=$(mktemp -d)
dotnet build tests/library/csharp -c Release
(cd tests/library/blood && blood build -o "$out/blood")
rustc --edition=2024 -A dead_code --crate-name http11 --crate-type=lib src/rattle/src/lib.rs -o "$out/libhttp11.rlib"
rustc --edition=2024 tests/library/rattle/checks.rs --extern http11="$out/libhttp11.rlib" -o "$out/rust"
BLOOD_CHECKS="$out/blood" RUST_CHECKS="$out/rust" python -m tests.library.handlers
```

The applications deliberately supply framing fields, a newline in a value, invalid final statuses and forbidden content. Each must produce one empty 500 and close. A separate exchange checks the configured three-byte body limit before 100 Continue. A 205 followed by a three-byte echo checks the exact boundary and the two-request quota.

## Follow the examples in the specification

[boundaries.py](boundaries.py) runs the [illustrated chunk and trailer example](../../spec). [deadlines.py](deadlines.py) checks that progress midway through a header or body does not restart its clock. Both commands accept a subset of the same language names as consumers.py.

```sh
python -m tests.library.boundaries
python -m tests.library.deadlines
```
