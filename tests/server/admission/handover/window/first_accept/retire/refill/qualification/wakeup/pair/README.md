# Can an early queue check absorb a late wakeup?

At eight places the [local rule](../../../../../../../../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
allows only one retirement per scan. Do not combine two retirements.
[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
allows idle closure. Keep the stricter one-second target from each
connect through complete verification, no surprise closes and another
GET on every surviving and new connection.

After a successful refill with continued demand, try scheduling the
next first observation as soon as both the refill is complete and a
whole interval has elapsed since the previous first observation.
Preserve at least 100 ms between first observations, 100 ms from
refill to the next decision, 50 ms of confirmation, and all eligibility,
claim, queue, handover, ranking and last-read checks. Never infer that
demand persisted from one check to another. Keep one turn at a time.

Compare with the [earlier wake](../known/) in both orders. A punctual
burst still needs at least 750 ms. Expect fewer additional delays
when a late refill is followed by a late first observation. Test a
controlled delay, no remaining demand, reuse during confirmation and
the original admission and cost checks. Preserve all misses. Use only
disposable builds.
