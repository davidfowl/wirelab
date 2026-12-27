# Can a full listener notice the first arrival sooner?

## Expectations before measurement

At eight places only one eligible owner can leave per turn. A queued
burst needs at least 750 ms for eight confirmations and the spaces
between them. In the [clock trial](../poll/) the first positive scan
could consume another 100 ms. Use the same full-workspace candidate
and test one change to how the watcher learns about new demand.

When a full scan finds an eligible owner, no claim and no queued peer,
keep listening for an arrival. On notification advance only the next
observation. Keep the timer fallback. Suppress this shortcut during
a confirmation and after any successful refill until its scheduled
next observation. Recheck occupancy, eligibility and demand. Keep
the 50 ms grace, 100 ms turn spacing, final readiness check, age,
oldest selection, handover protection and all upload and reply exclusions.
Never retire in response to the notification itself.

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
allows asynchronous close. Require the stricter [local policy](../../../../../../../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot).
Test the existing one-second target for **each** arrival through
verification, the exact set of displaced owners and every successor
GET. Vary the phase of arrival in the 8/8 burst. Expect an earlier
first observation, unchanged minimum spacing and no new losses.
Include a full listener without a new arrival. Keep all previous
failures. No production source changes.
