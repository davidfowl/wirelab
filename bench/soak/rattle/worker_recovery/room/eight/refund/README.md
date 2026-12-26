# Can one worker return unused memory after the last refund?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Eight-worker workload](../)

## Expected behavior before measurement

Use the [experimental collector](../../../allocation/bounded/) for both
arms. Record how many bodies each worker collects and the final vector
capacity. Record each reservation's return on the same worker. Only
the atomic refund that brings the budget back to capacity may trigger
cleanup. Require an actual 4 MiB body as well. A one-byte chunked
upload also reserves 4 MiB and must never trigger cleanup.

Compare the same native executable with and without a call to
`std::alloc::release_kept()` after that refund. No handler waits
for other handlers. The client sends no body before all eight grants.
Expect one cleanup per full wave when enabled, zero when disabled.
Expect lower retained RSS with cleanup. Check for extra CPU per reply
and delayed GETs. Keep the original 10% quiet growth, both peak limits,
two-second small GET check and every previous failure.

RFC 9110 §10.1.1 and local policy govern Continue. Require complete
bodies and successful successors under RFC 9112 §§6.3 and 9.3. Every
wave must restore the 32 MiB credit. Keep both fixed and chunked
uploads, reuse and turnover, 20 steady clients and the tiny control.
