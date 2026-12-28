# How much does sharing a Python interpreter change admission?

## Expected before the check

Keep the one-second admission rule in #303, RFC 9112 §§9.3.2 and
9.6 response order and closure, and the [same native Blood
example](guard_park.md). With eight workers and eight occupied seats
an active prefix rules out handing over that seat. The first possible
last suffix depends on 39 exchanges and 39 pauses of at least 30 ms.
With a 200 ms head start that leaves only 30 ms for everything else
through verification of the waiter.

Compare the original threaded driver with one Linux process per
incumbent. Include a synchronized thread start to distinguish the
start barrier from the change in interpreter sharing. Keep the [client code](../../../../tests/library/idle_slots.py)
including every original byte, verifier, close, reconnect, sleep and
the waiter. Check 328 incumbent replies per launch and grade the
actual waiter from start to verified reply in all three arms. No retries.
Use one, two and four watches once per arm and repeat independently in
reverse order. Keep CPUs 0 and 1 shared by both programs.

Separate interpreters might reduce time from send return to verification
when replies arrive together. They can also increase CPU cost, change
scheduling or delay starting the waiter. Report the actual lead of the
first finisher. Check whether it would still attempt in time with
exactly 200 ms of lead on the same observed path. Keep that calculation
separate from the gate. No change to the production server, admission
workload, original verdicts or release criteria.
