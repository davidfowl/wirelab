# Do the same transfers overlap on four CPUs?

[Two CPUs](direct_guest.md) shared by the server and driver allowed
complete visits but no overlap. Earlier [worker diagnostics](README.md#can-one-room-use-workers-from-the-whole-listener)
shared four CPUs and observed overlap on another workload. Check whether
the same staged burst can reach two simultaneous visit intervals when
both processes inherit that wider mask. CPU eligibility does not guarantee
execution. Keep the two-CPU checks and every missed witness.

Run [room hints](fanout.md) then [linear transfers](direct_guest.md)
once each, one staged GET per connection on 192 peers plus exact setup
and reuse checks. For independent reproduction reverse the order.
Use the same marked binaries, four watches, eight request workers,
512 total seats and original replay checks. Require two complete
overlapping helper visits from one publication inside the staged
interval. Keep exit 1 for any missed witness. Sample every visible
thread's allowed CPUs when the child is stopped and after reuse.
This is a scheduling diagnostic only.
