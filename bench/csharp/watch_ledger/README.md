# Where does the watch send ready sides?

[The previous experiment](../batch_vote/) could match an HTTP watch
thread at both CPU samples in one of 72 launches. A process can keep
serving while the thread doing it changes.

## Prediction and rule before capture

On the Linux C# listener, a ready operation has one owner until
execution ([connection policy](../../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection)).
Count one choice and one matching execution for every side found.
Count one new watcher and one outgoing watcher for every takeover
after pending work completes. Do this in a private build. Keep the
actual selector, timeout and takeover rules.

Try two short four-sender windows with four active sockets and
3 B or 64 KiB bodies. Expect the rolling cost rule to account for
most handoffs. Count separately the deadline, blocked-handler pause,
worker limit and takeover drain. Distinguish read from write sides.
Use the existing eight-probe blocked-handler check, then omit a
takeover count without changing how anything runs. The wire check
should still pass while accounting fails. This is a diagnostic, with
no speedup claim or change to the public listener.

## What can we change?

In the first pass, 4,296 of 4,394 pool dispatches for 3 B and 4,665
of 4,755 for 64 KiB were under the cost rule. That includes the
rest of each batch after the first such dispatch. Sharing short
circuits the deadline test. A late operation could still have gone
to the pool without that rule.

In a separate copy, count only switches caused by cost, then those
still inside the 200 µs budget at observation, then just the switches
in a batch of two. That last group identifies a narrow alternative.
Serve one more side only when it would finish a pair within the
decision budget. The operation itself could take longer. Keep every
deadline check, the standby and the forced pauses.

## Intervention planned after the two observations

For 64 KiB the second observer saw 1,668 switches within budget
and only 311 on pairs. Test the broader option of serving up to two
sides before sharing on cost. Apply the 200 µs test from the second
side as before, with no changes to pauses or takeover. Recheck the
normal and deliberately incomplete counters on the blocked handler.
Use one short instrumented window for each body and both orders on
64 KiB in a fresh build with all instrumentation removed. Keep both
original controls, all deadlines and the existing CPU rule. A pair
of launches per build can reject an idea but cannot establish a win.
