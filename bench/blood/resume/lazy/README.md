# Keep a cursor only for an unfinished head

[#291](https://github.com/davidfowl/wirelab/issues/291) · [Earlier layouts](../layout/)

## Expected behavior

RFC 9112 [§2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
defines message layout and [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires ordered replies. Keep [the local connection policy](../../../../spec/CONNECTIONS.md),
one head deadline and the announced final response at the request
limit. Preserve exact bytes and saved positions for suspended heads.
No second copy at handoff, no repeated backward search through a
previous prefix. Leave the connection place alone. Preserve the
stock slot size and avoid writing the cursor on ordinary completions.
Keep the same probe limit, ordinary throughput and p99 criteria.
