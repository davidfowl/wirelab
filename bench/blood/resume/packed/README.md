# Can a cursor fit the shipping slot?

[#291](https://github.com/davidfowl/wirelab/issues/291) · [Previous experiment](../)

## Expected behavior

RFC 9112 [§2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
defines message syntax and [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires ordered responses. The cost bounds below are local policy.
Keep the exact incomplete head, its deadline and the connection's
original place through each handoff. Start each pipelined head with
a fresh cursor. Recover both the place and the last line start from
one existing 64-bit word. Test the saved offset against an independent
prefix search and require the previous combined design's work counts,
with the stock slot size. The scanner must never search a prior read
backwards and there must be no second explicit copy at suspension.

Keep the previous prompt, split, trickle and deadline guards on the
ordinary example. Do not adopt a smaller slot at the expense of a
missed probe, a slower ordinary path or a worse tail. This is a
disposable experiment against 9f587a2d.
