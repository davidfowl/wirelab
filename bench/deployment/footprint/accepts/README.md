# Do we need an outstanding accept for every slot?

[Memory #296](https://github.com/davidfowl/wirelab/issues/296) · [Capacity comparison](../) · [Diagnostic captures](heap.jsonl)

## Release the permit before calling the handler

The shipping [listener](../../../../src/csharp/Server.cs) registers each
worker before any can accept. A disposable [variant](limit.py) adds a
four-permit SemaphoreSlim *after* the common launch decision. Cancelling
the accept token wakes waiters. On acquisition we recheck stop and drain,
then release in a finally block before retry delay or application code.
The semaphore is disposed after the aggregate wait. Neither the 1,024
slots nor the request, response and idle policies change.

[Progress](Progress/Program.cs) holds 16 handlers until every one enters.
Each socket then serves a second request. Another 16 clients fill the
slots. A 17th queues before stop and the next listener must answer that
same connection. Both generations must drain and all 49 requests must
complete. This passed with and without the limit. Moving release past
the handler stopped at **4 of 16** after ten seconds.

[Accepts.tla](Accepts.tla) starts after successful publication. With
16 slots, four permits and one peer queued per slot, weak fairness of
work means a continuously enabled work step eventually runs. Stop is
optional. With no stop all handlers must enter. After stop, all slots
must finish. Waiting, accepting, held and finished sum to 16. A permit
belongs to an accept or is free. TLC explored 680 distinct states. Late
release violates progress at four held handlers with twelve waiting.
Stranding semaphore waiters deadlocks. Omitting a release on accept
cancellation breaks accounting.

The model checks one wave with interchangeable peers. It treats dispatch
and release as one action and assumes cancellation and handler cleanup
can progress. It omits retry, scheduler timing, refill, generation changes
and the race between a completed accept and stop. It is not a refinement
proof of SemaphoreSlim or the library. The [live startup cases](rollback.py)
separately checked 62 stop, setup failure and held-join schedules with
the existing [publication hooks](../../../../tests/server/shutdown/slot_start/).
The [contract](../../../../spec/SHUTDOWN.md#when-is-a-listener-ready)
is local host policy.

## One failed timing series

[29 completed starts](interrupted.jsonl) precede a socket-count failure
in the unchanged build on the fourth fresh-connection triple. The first
runner discarded the mismatched count. The client waits after redialling
and the handshake can finish before accept. We cannot identify the cause
from that run. The repeat records the first observation and allows the
fresh case up to one second to resample after timing. It keeps the original
PSS reading. The full count is still required. No incomplete triple or
earlier launch contributes to the repeat.
