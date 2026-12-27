# How many workers need to wait ahead of demand?

## Expected behavior

Local #257 policy. Keep [§630](../worker_pages/) intact. Test native
2164d601 including #276. Count in-flight accepts before the accept
lock where preparation is possible. Preserve publication, stop,
ordered successors, body credit and RFC 9112 §§6.3, 7.1 and 9.3.
Keep the guarded wait for any worker that served a guest. All 64
workers must still be able to enter different blocking handlers
before any of them can leave.

The earlier disposable gate allowed indices below busy + 2 to enter
the poll. A burst can make another worker commit pages on its first
use. Keep two places open when quiet. Once a worker is busy, try
leaving one extra place open instead of two. No pending timer or
already waiting worker is taken off a poll. This narrows eligibility
for each given busy count. It cannot bound the actual population of
workers or their resident memory across different schedules.

Compare unmodified shipping, the port and the narrower gate in both
orders under the ordinary inherited page policy. Retain cold fixed,
tiny, partial and mixed requests, no warmup, no additional settlement
and no runtime policy changes. Reject quiet growth above 10% at any
later sample, a peak above startup plus 64 MiB, a GET over two
seconds, loss of per-client progress, credit or replies, and failed
stops. Check CPU, memory and reader coverage separately.
