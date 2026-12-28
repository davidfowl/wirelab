# Can a fresh queue check protect a returning Blood client?

## Expected before measurement

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
allows an idle connection to close. The [local policy](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
requires a full listener and a waiting connection. In #303 one
stable waiter should displace only one eligible owner, even at 24
places where a turn can spend three. With zero waiters keep everyone.
With two admit both. Verify another GET on every survivor and newcomer.
Require each reply in strictly less than one second from connect.

Compare the shipping listener at e97c1911, a disposable port of the
[guarded refill](https://github.com/davidfowl/wirelab/commit/79bc6b98)
and that port without the in-loop queue check. Expect 3, 1 and 2
retirements for a single arrival at 24 places. An unsuccessful accept
should leave an empty seat and stop the last arm. At eight places
all three should agree. Keep the new served-request decision, final
read, announcement, 100 ms claim and 50 ms second check.

Check the ordinary crowded, full and paired phases separately. Preserve
every original verdict. A fast newcomer cannot compensate for a lost
reused request. Check a returning owner against the arrival too.
A passing count alone cannot identify which client was displaced.
