# Refill the just-released Blood seat before polling again

Expected before measurement for [#303](https://github.com/davidfowl/wirelab/issues/303).
In [§665](../drain_events/) the revised watch prevented a successor
overtaking the delayed worker, yet the last drain crossed the group
deadline. When the clock finds a vacancy with held reports, try one
ordinary nonblocking accept on the same watch. Avoid a poll if the
table is full again and there is already one grant to dispatch.
Expect less delay from vacancy to refill and more time left before
the last protected pop. Verify that with native timestamps. No
prediction about speed from the number of calls alone.

Retain the guard at reply time, the original 100 ms drain, the
750 ms cutoff and every local test. Each owner must get a verified
response, [announced close](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
and EOF. Keep one second strictly from each connect attempt through
response verification, and require reuse on every replacement.
Keep the 35 ms delayed worker, independent sends, serial tests and
ordinary examples without logging. No change to shipping code.
