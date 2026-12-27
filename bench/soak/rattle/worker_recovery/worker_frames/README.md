# How much of the quiet growth comes from the download callback?

## Expected behavior before measurement

Keep [the full stage](../fixed_stage/) and both fixed schedules
from [§678](../first_reservation/). Isolate a user of the worker
stack in the native Rattle diagnostic. The per-response scratch
block is 16 KiB. Replace it in a disposable adapter with one
immutable pattern of 16,634 bytes per process. Keep RFC 9112
§6.3 framing, exact content and all writes of at most 16,384
bytes including the last partial one. A response must continue
to own its data if the other writers finish first.

Expect fewer resident pages on workers serving downloads.
Keep the original checks on whole-process quiet growth (10%),
observed peak (startup plus 64 MiB), credit recovery, progress,
deadlines and shutdown. Separate active server CPU, replies per
active second and driver scheduling. Account for any extra cost
on the paths that do not download. Check the other large frames
for comparison. No shipping or workload changes.
