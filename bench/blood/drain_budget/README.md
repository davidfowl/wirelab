# Which Blood owner waits longest?

Expected before measurement for [#303](https://github.com/davidfowl/wirelab/issues/303).
Keep the [§656](../drain_dispatch/) seat check and 750 ms group cutoff.
Keep its single claim, final read, two queue checks, oldest eligible
idle selection and full configured drain. Each returning owner must
get a complete response, [announced close](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
and EOF. Require all eight new connections to get their verified reply
in strictly less than one second from their own connect attempt and
serve a second GET. These are local targets. No shipping edits.

In the reverse delayed burst the second owner started near 132 ms
and finished last around 1,109 ms. The last two arrivals missed.
Try serving held reports in the order the watch takes them. A later
join must never move ahead of an earlier join. This should reduce the
longest return wait if reports arrive in send order and service times
stay the same. It cannot shorten eight consecutive 100 ms drains.
Keep the original client and independent writers. Separate scheduled
sends, kernel receipt of the first reply byte and user verification.
Measure remaining time on each arrival and the worst owner wait.
