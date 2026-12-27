# Does guarded idle release make the shared upload stage viable?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Shared stage](../shared_stage/) · [Keep one free](../keep_one/)

## Expected behavior before measurement

Keep the ordinary owning API, prior grants through completion,
fixed and chunked decoding, ordered successors, all 64 workers and
the existing shutdown decisions. Keep the 32 MiB credit limit,
startup plus 64 MiB peak, first quiet RSS plus 10%, two-second
small GET deadline and per-client progress. No extra settlement,
warmup, barrier or sustained load. Keep all earlier failures.

On an isolated copy combine the shared stage for large bodies with
guarded idle return. A worker may return unused pages after 500 ms
of inactivity only if at least one other worker is still counted
as waiting. A single worker skips this return. The server changes
no request handling or scheduling in response to measurement probes.

Expect lower peaks than ordinary during large uploads and lower
quiet residency than staging alone. A smaller denominator can still
fail growth. Compare both orders, retain the one-byte negative
control, and reject promotion on a miss.
