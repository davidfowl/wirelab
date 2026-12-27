# Does precompilation help the next listener?

## Expectation before measuring

The [fresh process result](../) includes runtime initialization. Test
whether the same deployment choice reduces the [#234](https://github.com/davidfowl/wirelab/issues/234)
cost after the process has already served requests. Start with an
unmodified Http11 library and its ordinary 128-slot gate. Keep
[borrowed listener ownership](../../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready).
A repeated listener must serve every queued request exactly once in
aggregate, reply 200 with the correct Date format and exactly two
payload bytes (RFC 9112 §6.3), drain, and leave every peer at EOF before
the next launch. Require one front handler on the designated request.

Use the existing two reader placements and six rotated triples of
processes per placement, with two JIT controls and one Native AOT
candidate per triple. In each process queue one GET then 128, with
five warmups and 25 measured launches at each depth. Retain warmups
separately. Require both differences against the controls to exceed
their spread. Judge complete front reply and last handler from the
listener call together, with send to reply as a separate check. Keep
the fresh and repeated results separate, including when they disagree.
Report tails, server CPU, managed allocation and reader scheduling.
