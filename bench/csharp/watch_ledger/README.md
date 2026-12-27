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
