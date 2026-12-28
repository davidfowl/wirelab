# Can the producer write again after a failed segment?

**Once a segment fails, every later write must fail.** Even an empty
retry must leave the transport alone. A handler that ignores both errors
and returns success cannot finish the response or release the next GET.

## Three libraries, one rule

The peer already has another GET in the input buffer. We interrupt the
first response at the final LF of a data chunk. Either the transport fails
before accepting that LF or it accepts the entire chunk and returns at
or after the deadline. The handler retries twice, once with an empty
slice and once with data. A second run reverses the order.

| Fixture | Transport failure | Deadline case | What the handler sees on each retry |
| --- | --- | --- | --- |
| [Native Rattle](../../../src/rattle/checks/server_handoff.rs) | Vector returns zero | Last byte accepted after a 50 ms delay | `BrokenPipe` |
| [Blood](../blood/response_writes.blood) | Vector returns zero before expiry | Scripted clock charges 1 ms per byte, finishing one tick late | `false` |
| [C# on .NET 11](../csharp/WriterRetryChecks.cs) | Stream accepts CR and throws `IOException` | Manual clock reaches 50 ms with timer callbacks held | `InvalidOperationException` |

Blood exposes the same Boolean for both first failures. Its
[transport](../blood/window.blood) records the vector return and
accepted byte count independently of the exchange report. C# has no
short count on `Stream.WriteAsync`. The fixture checks the exception
instance or the live cancellation token, clock and response prefix
before either retry. It records `error` for the exception. Blood and
Rattle record `zero`. All three check the original outcome exactly once.

## Follow a Rattle write

A streaming handler writes 16 bytes. The transport takes all but the last
byte of the encoded chunk on its first call. On the second call it either
returns zero or takes the last byte after sleeping for the entire 50 ms
write budget. In both cases the handler ignores the error, tries an empty
write, tries `again` and returns success. A second GET is already waiting.
We repeat each case with the data retry first. Otherwise a writer that
starts refusing data only after an empty retry could pass.

| Last byte | First error | Each retry | Only exchange counted | Bytes after the headers |
| --- | --- | --- | --- | --- |
| Missing | WriteZero | BrokenPipe | TransportFailed | Chunk missing its final LF |
| Accepted late | TimedOut | BrokenPipe | ResponseTimeout | One complete data chunk |

Neither reply has the last chunk or the promised trailer. [RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1)
defines the last chunk and [§8](https://www.rfc-editor.org/rfc/rfc9112#section-8)
defines incomplete responses. [ResponseBody::write](../../../src/rattle/src/lib.rs)
adds a local promise. The first failure sticks even if the callback returns
success. The server must never invoke the handler for that second GET.

The [native fixture](../../../src/rattle/checks/server_handoff.rs) inspects
the exact errors and bytes, flushes, vector calls and every outcome
counter. It snapshots transport calls and write timeout updates around
both retries. Checking bytes alone would miss a call that wrote nothing.
The fixture pairs each result with whether the slice passed to the
writer was empty. It compares the observed order with the scheduled one
before emitting marks. Otherwise two identical runs with different
labels could appear to cover both orders.

## Replay

With [the pinned tools](../../../scripts/setup-toolchains.sh) installed,
run from the repository root.

```sh
source env.sh
bash scripts/ci/vigil.sh
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
(cd tests/library/blood && blood check && blood lint && blood build -o checks)
dotnet build tests/library/csharp -c Release
python -B -m unittest tests.library.writer_retry.test_check
python -B -m tests.library.writer_retry.check --server rattle
python -B -m tests.library.writer_retry.check --server blood
python -B -m tests.library.writer_retry.check --server csharp
```

Vigil CI judges the archived [Rattle](../../../spec/vigil/traces/writer_retry.trace),
[Blood](../../../spec/vigil/traces/writer_retry_blood.trace) and
[C#](../../../spec/vigil/traces/writer_retry_csharp.trace) traces without the
server toolchains. The last three commands run the fixtures, print build
hashes, judge all seven properties and compare fresh marks with the
archive. Rattle also requires an exact match with its adjacent native
verdict. Hashes identify the recorded builds. A rebuild can have a
different hash and the same marks. Use `--record` only when deliberately
refreshing a server's evidence after a successful judgment.

## Challenge the rule

To challenge the check, remove only the failed-state guard in a
disposable sibling checkout so both builds see the same pinned tools.

```sh
control=$(mktemp -d "$PWD/../writer-control.XXXXXXXX")
git worktree add --detach "$control" HEAD
(
  cd "$control/src/rattle" || exit 1
  sed -i '/^        if self\.failed\.is_some() { return Err(io::ErrorKind::BrokenPipe.into()); }$/d' src/lib.rs
  git diff -- src/lib.rs
  bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks
)
ulimit -c 0
python -B -m tests.library.writer_retry.check --broken "$control/src/rattle/bazel-bin/handler_checks"

sed -i '/^    if output.failed { return false }$/d' "$control/src/blood/response_stream.blood"
(cd "$control/tests/library/blood" && blood build -o checks)
python -B -m tests.library.writer_retry.check --server blood --broken "$control/tests/library/blood/checks"

sed -i 's/if (busy || failed || next < 0)/if (busy || next < 0)/' "$control/src/csharp/HttpResponseBody.cs"
dotnet build "$control/tests/library/csharp" -c Release
python -B -m tests.library.writer_retry.check --server csharp --broken "$control/tests/library/csharp/bin/Release/net11.0/Checks.dll"
```

Each command runs the original fixture first. The altered Blood build must fail
at the assertion on the two retry results. The altered C# and Rattle
builds must report both retries accepted and extra transport activity
before failing their specific assertions. A timeout or unrelated crash
fails the experiment.

The [model](../../../spec/vigil/writer_retry.vigil) has one writer, one
segment and one successor. Both failures in both retry orders are connected to
each fixture. A success scenario and five deliberate changes test
the rule in isolation. The first mark and the reported outcome use 1 for a
transport failure and 2 for a timeout. Retry marks record acceptance. The
remaining marks record extra activity, a terminating chunk and
successor dispatch. Ticks indicate order only. The fixture uses a scripted
transport. These checks cannot establish kernel timing or general
correctness across arbitrary concurrent writers.

## What did the controls show?

In [#387](https://github.com/davidfowl/wirelab/issues/387), the altered
C# library passed the previous 32 deadline cases. Both retries then
succeeded and the transport received another call. The altered Blood library
passed the first 32 write schedules and reached the new retry assertion
after a zero return. A deadline-only test can miss a missing guard
because the expired clock alone can refuse both retries. Testing a zero
return with time left separates those rules.

The [segment proof and TLC checks](../../server/segment_deadline/)
ask a different question. Lean checked the extracted deadline comparison
in seven Blood writer definitions and rejected a version accepting
equality. TLC explored 53 distinct states for one accepted segment with
weak fairness for the worker. It also reproduced a stop between the last
cancellation check and completion. The producer can only act on samples
it has already taken. Neither result establishes that every retry reaches
the correct guard in each executable.

## What escaped the previous Rattle checks?

We compared the [previous fixture](https://github.com/davidfowl/wirelab/blob/ba9f094f/src/rattle/checks/server_handoff.rs)
with this one. To repeat the previous run, restore that single file in
the disposable checkout with
`git -C "$control" restore --source=ba9f094f -- src/rattle/checks/server_handoff.rs`,
rebuild the same target and run its `--server-write-budget` command
directly. The old fixture produces no retry marks.

Both library variants passed native Rattle verification. The guard
was outside the behavior required by those proofs. The original fixture
stopped calling the writer after the first failure. It could therefore
pass even when both subsequent calls would succeed.

For the recorded run we replayed the audited Bazel actions with the
pinned native compiler and cached, unchanged dependency outputs. We
rebuilt the library through typing with and without the guard, and each
fixture through verdict and publication. Each executable matched its
verdict byte for byte. The comparison did not repeat the toolchain bootstrap or the full
repository verification.

| Fixture | Guard | Native result | Executable SHA-256 prefix |
| --- | --- | --- | --- |
| Previous | Present | 261 vector schedules passed | `d8956b396ea8cd08` |
| Previous | Removed | 261 vector schedules passed | `b8d82a4caaca06f7` |
| Both orders | Present | 263 vector schedules passed, four traces judged | `4bcdd693c31c11bc` |
| Both orders | Removed | Both retries succeeded after zero, extra output attempted, assertion failed | `a389753d078af161` |

All four runs first passed five custom transport checks and 20 write
budget checks. The altered build stops at the empty retry assertion
after recording both results. It cannot tell us how that build would
handle the later timeout schedule.
