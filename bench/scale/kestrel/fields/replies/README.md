# Should a borrowed handler reuse fixed replies?

## Decision before measurement

The [earlier borrowed endpoint](../) creates a fresh HttpResponse
around one of six private bodies on every GET. Compare it with a
disposable handler that constructs six responses once and publishes
them only for reading. No new server API or cross-request input cache.
The server must still generate Date and decide connection lifetime
and framing per write under RFC 9110 §6.6.1 and RFC 9112 §§6.3, 9.3.
Preserve case-insensitive initial names, exact field values and line
order under RFC 9110 §§5.1, 5.3, 5.5. Check all six choices, including
missing and repeated fields, and a deliberately wrong lookup.

Use the same binary and four-client driver for both modes. Compare
short GETs, 50-field GETs and the 50-field case with 64 KiB replies.
The short path never selects the field. Vary the chosen body on the
wide requests. Keep duplicate processes for each mode in five shuffled
rounds. The slower cached copy has to beat the faster fresh one by at
least 10% server CPU and by more than the fresh spread in all five
rounds for that shape. Keep allocation, memory, client cost and tail
separate. A single-host measurement cannot set a release budget.
