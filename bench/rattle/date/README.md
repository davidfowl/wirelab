# Can a Rattle worker reuse the last Date?

[RFC 9110 §5.6.7](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.7)
requires IMF-fixdate when sending an HTTP date. [§6.6.1](https://www.rfc-editor.org/rfc/rfc9110#section-6.6.1)
calls for the best available approximation of generation time. Preserve
the original 29 bytes from the same clock sample. Read the clock
at every response. Reuse only when the sampled whole UTC second
equals the last successful second on this worker. Rebuild the status
line every time. On rollback, render the earlier value. Keep failure
for an unavailable or unrepresentable sample.

Compare two disposable builds on 9b7fcb98 with [#382](../follow/)
and #257. Keep the default reader, admission checks and work bounds.
The C# [date cache trial](../../dotnet/date/) found no gain. Rattle's
original formatter computes the calendar and allocates a temporary
String. Test whether skipping that work saves CPU on repeated GETs.

## What actually runs

[cache.patch](cache.patch) creates one empty stack entry inside the
`run` closure for each ordinary server worker. A visit borrows that
entry via its temporary `room::Slot`. The worker uses its own entry
even when helping another room. The idle socket carries no Date
state. The value is an optional pair of a u64 and 29 bytes in a
`Cell`. The two calls to `Response::envelope` can use it. Unrelated
date generation such as direct error replies, standalone transports
and the graceful worker path still uses the original function.

`date::cached` checks the clock first. `rendered` copies a hit or uses
the original formatter on a miss. A failed conversion leaves the old
entry intact. Subsequent samples must still match that entry exactly
for reuse. Response allocation, byte validation, status formatting,
deadlines, and the handler remain on the measured path.

The first export command used the wrong Git working directory and
stopped before compilation. After fixing that, [rejected.patch](rejected.patch)
passed a compatibility probe but failed the native Contracts stage.
The pinned codegen interfaces do not describe
`std::thread::local_key::LocalKey`. Only the explicit worker
entry went on to native measurement. No compiler or contract changes.

[compat.py](compat.py) uses the actual patched date module under rustc
with an injected clock and a formatter call counter. It checks repeat
statuses, the epoch, leap day rollover, rollback, pre-epoch, the year
9999 boundary, overflow and eight separate worker entries. It catches
reuse of a future or stale date, forced reformatting and a false cold
hit at second zero. This exercises cache decisions outside native Rattle.

[Date.lean](Date.lean) proves equivalence to uncached sampling for
any finite history from a valid entry. It assumes a pure formatter
and models representable output by its string. [Date.tla](Date.tla)
checks all interleavings of two fixed five-sample histories at lookup
granularity. TLC found 36 distinct states. Returning a future or
invalid cached date and updating the other worker's entry break the
invariants. These models assume one caller at a time per worker.
They do not verify the Gregorian calendar, system clock or generated
machine code.
