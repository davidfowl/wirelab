# Does a second idle pass recover late frees?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Guarded staging](../shared_idle/) · [Earlier cold misses](../process_pages/)

## Expected behavior before measurement

A worker's first cleanup can run while another worker still owns a
buffer. The owner can drop that buffer later without waking its
allocating thread. Try one follow-up after another 500 ms idle, only
after a successful first return. For both passes, leave at least one
other waiter counted when claiming cleanup. A real guest cancels any
follow-up and starts a new cycle. A skip disarms the timer. No loop
of cleanup passes, barrier, forced settlement or worker retirement.

Keep the existing single-pass policy as a distinct control. Preserve
its stronger one-release-per-guest check and show where the new
experiment fails it. Count guest visits, guard claims, completed
returns and denied attempts by worker. A return alone cannot tell us
whether any page was unmapped.

Use the same 64 workers, full credit checks, 10% cold growth and
startup plus 64 MiB peak. Require the original fixed, tiny, partial
and mixed work, deadlines, responses, per-client progress and clean
stop. Preserve all earlier failures. No change to system settings,
production code or release gates.
