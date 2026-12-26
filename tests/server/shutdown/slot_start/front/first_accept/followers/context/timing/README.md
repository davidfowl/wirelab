# Does capturing the owner help the first queued reply?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) · [Launch checks](../)

## Expected behavior before capture

Keep the local [listener ownership policy](../../../../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready).
Register all 128 workers, own their aggregate and commit once before
accepting. Require every queued GET to reach the handler and receive
the exact 200 response, Date, length, two body octets and EOF under
the existing driver (RFC 9112 §6.3). The handler and retry timer
must stay off the launcher's stack.

Compare the stored launch task with the [temporary split](../../variant.py)
using ForceYielding and ContinueOnCapturedContext for the owner. The
first worker can take a socket before the broadcast. An earlier accept
need not mean an earlier complete reply. This console host normally
has no caller synchronization context. Check that assumption at launch.
No speedup follows from the earlier custom-context simulator pass.

Keep the [matched driver](../../reader/wait/), its process rotations,
one and 128 queued GETs, overlapping and separate CPU masks, ordinary
and already waiting readers, five warmups and 25 measured launches per
queue per process. Compare each candidate median to both stored runs
in its block. Both gaps must strictly exceed the controls' spread.
Keep the original per-metric decisions. Also count blocks with an
earlier complete front reply and classify last handler entry in those
same blocks. An unclear last-handler result cannot establish absence
of regression. Inspect p95, server CPU and allocation, client CPU and
runnable wait separately. Preserve infeasible clock observations.
Keep the current launch unless progress repeats across placements
without sacrificing ownership or the last handler. No sustained runs.

## Independent repeat plan

The first driver records a label from the generated console source
and hashes both binaries. Reviewer independent_wave observed that
consistent substitution of a different library with matching fields
could pass those checks. Keep that series. For the repeat use a
shared constant in the library for the actual ConfigureAwait argument
and read it through a nonconstant property from the loaded library
after each measured loop. Require 5 (ForceYielding plus capture) on
the split arm and 0 on the stored arm. A detached owner uses 4.
Check that the same labelled driver rejects that substitution. Use
the same client order and masks. Keep the two series separate.
