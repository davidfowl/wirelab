# When does a free place prevent another retirement?

[Issue #303](https://github.com/davidfowl/wirelab/issues/303) · [Previous full-room comparison](../)

## Expected behavior before capture

RFC 9112 §9.5 allows asynchronous closure. Our stricter local rule asks
the [64-attempt watcher](../build.py) to retire an original quiet peer
only when every slot is in use and a new connection is pending.
Recheck after each admission. Keep the oldest eligible choice, the
50 ms confirmation, the final readiness poll and the 600 ms protection
after a handover. A voluntary departure frees a slot without consuming
an arrival. If a client leaves *after* a retirement, that retirement can
still be valid. Count every completed arrival under one second and
verify every remaining original and newcomer on its own connection.

Compare the unmodified Blood example and the disposable refill build.
Stagger the bursts independently of the departure schedule. Record
client start, actual send and verified reply, and distinguish successful
reuses from connections opened to replace lost peers. Time the ordinary
builds separately from an instrumented watcher. Never credit a close
on the client as an available place until the server records it.
The original one-second extension and unmodified small-room schedules
remain controls. Retain any missed deadline or reuse failure.
