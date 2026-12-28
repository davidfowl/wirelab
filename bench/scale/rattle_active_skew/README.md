# Does a balanced listener keep working when the busy clients cluster?

The #370 store shares eight request workers among independent
watchers. A worker can only serve its room. With 1,000 warmed
connections keep the same 100 active through twenty waves, then
require a checked reply from every original connection. Compare
a single busy room with a spread of active peers across all rooms.
Expect fewer rooms to help when work clusters by giving a busy room
more workers. Test two, four and eight rooms with the same native
build, workload, eight workers and 1,024 occupied places.

Check membership before and after timed work. Report dispatch delay,
exchange time, process CPU and memory. Include the pinned stock and
Hyper stores. Keep every failure. This is a scheduling experiment
on the existing non-shipping build. It changes no server code.

The four-launch pilot is a setup check. It verified 8,000 timed
replies and rechecked all sockets. The Go driver's first comment
described the original benchmark. In this version only the selected
100 peers run a goroutine each during timed work. The main experiment
corrects that comment and keeps the same measurement logic.
