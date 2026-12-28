# Can the producer write again after a failed segment?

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
python -B -m unittest tests.library.writer_retry.test_check
python -B -m tests.library.writer_retry.check
```

Vigil CI judges the [recorded marks](../../../vigil/traces/writer_retry.trace).
The last command checks the executable against its adjacent native verdict,
runs the schedules again, judges fresh observations and compares them
with the recorded marks.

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
```

The [model](../../../vigil/models/writer_retry.vigil) has one writer, one
segment and one successor. Both failures in both retry orders are connected to
the native fixture. A success scenario and five deliberate changes test
the rule in isolation. The first mark and the reported outcome use 1 for a
zero write and 2 for a timeout. Retry marks record acceptance. The
remaining marks count extra activity, a terminal trailer block and
successor dispatch. Ticks indicate order only. The fixture uses a scripted
transport. These checks cannot establish kernel timing or general
correctness across arbitrary concurrent writers.

## What escaped the previous checks?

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
verdict byte for byte. This comparison reused the two library builds
across fixture changes. It did not repeat the toolchain bootstrap or
the full repository verification.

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
