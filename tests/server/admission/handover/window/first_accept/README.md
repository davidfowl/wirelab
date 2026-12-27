# Where did the new Blood client wait?

Keep [all earlier losses and tail waits](../watch/batch/qualification/parked/cadence/dispatch/).
On the current Blood listener, split clients hold the beginning of the
next GET across each requested 30 ms pause. They cannot be retired like
idle clients. With eight places and eight such owners, a ninth client
can have a complete GET queued for over one second even if every worker
runs promptly. Predict a long delay before acceptance and little delay
between acceptance and a worker's first visit. Repeat with a ninth
place as a capacity control. Keep all eight clients and all their GETs.
Apply the same clocks to the 2,048-reply workload with reconnects.

Keep the [ordinary progress tests](../busy.py) and their limits. Count
every complete first reply at or beyond one second separately. Use
time from connection attempt to verified receipt including any client
delay. Record both actual receipt and a lower bound independent of the
new client's scheduling. Compare unmodified and traced native examples.
A larger deployment limit cannot qualify the eight-place build.
