# Can completed lines skip a second async wrapper?

## Local decision before building

The [§655 native traces](../jit_repeat/) show the .NET 11
runtime-async method Wire.RequestLine compiling twice. It runs
for the start line and every header, even when Wire.LineBytes
already has the result. Keep the same parser and limits. In a
disposable server build, return the original ValueTask on success.
For every other completion state, await it once inside the original
exception translation. No protocol, dispatch, socket or timer
change is intended. Only the performance of ordinary traffic is
at issue here.

Require the same stock host and client and .NET defaults. Check
a complete Host field delivered in two reads with zero, one or
both reads suspended. Withhold the second fragment in a controlled
build that drops the pending result. Expect the original fixture to
notice. Keep the controls out of the paired CPU comparison.

Repeat the §664 four starts with the candidate in the middle two
slots. Keep all four fixed windows, 10% and strict spread tests and
the requirement for matching flat compilation counters before any
execution-cost inference. For each window, count only matched thread
CPU observed strictly inside the Go client's wall interval. Keep
the outer process CPU as the decision clock. Report missing interior
samples. Independent replay and further coverage would be needed
before changing any shipping code.

## Decision after the first control

The [first build](controls.jsonl) added 128 bytes per request on
field suspension, so do not time it. Try the same branch as
ReadLineBytes, using TryBufferedLine and forwarding its stop offset
to ReadMore on a miss. Keep the existing catch clauses around
ReadMore. Never rescan a partially buffered line. Require the split
controls to pass with no allocation increase over stock in all four
modes before the paired comparison.
