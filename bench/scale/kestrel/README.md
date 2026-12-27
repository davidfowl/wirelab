# What part of the C# and Kestrel gap belongs to the application?

## Protocol and experiment before measurement

Revisit the four-sender [scale](../) GET for 3 bytes and 64 KiB on
Linux. Each fresh process stores the same bytes via PUT, then serves
a fixed path over four persistent connections. Preserve the driver’s
status, framing (RFC 9112 §6.3), byte and reuse checks. A normal GET
in this workload contains no conditional request fields. An ETag is
optional here (RFC 9110 §8.8.3). The controls below are benchmark
applications only. They make no claim about conditional GET behavior.

Compare the original Kestrel application, the same Results.Bytes route
without computing an ETag, and a terminal RequestDelegate retrieving
the same dictionary value and writing the known length and bytes
directly. Compare WireLab to a repeat of itself and the same build
with its documented portable socket switch. Keep the same framework
runtime, server GC, request path and payload for each size. Check
server CPU and driver scheduling separately. Report changes within
rounds, the control spread and the existing scale tie range. No result
identifies a pure parser cost. No upstream engine is modified.
