[Tests](../library/README.md) / Differential fuzzer

# Do the three servers read the same bytes the same way?

Every other parser test here is a case someone thought of. `differential.py` makes its own. It builds requests from a grammar that mostly makes valid ones, picks an odd spelling now and then, damages some bytes, and sends the result to the C#, Blood and Rattle example servers. Every tenth or so input is also sent in pieces.

```sh
python -m tests.fuzz.differential --seed 1 --cases 4000
```

## What it compares

| Check | A failure means |
|---|---|
| The three servers' replies, byte for byte, after removing `Date`, `Content-Type` and reason phrases | The servers disagree. They share one decision table, so this is a bug in one of them. |
| The same input whole and in pieces, per server | A server's answer depends on how the bytes arrive. |

A difference is shrunk before it is printed: bytes are removed while the difference remains.

## What it found

| Finding | Fix |
|---|---|
| C# sent a short text with a 505 and Blood and Rattle sent none | All three send it, as [RFC 9110 §15.6.6](https://www.rfc-editor.org/rfc/rfc9110#section-15.6.6) suggests |
| All three took `Transfer-Encoding: chunked,`, `,chunked` and an extra empty `Transfer-Encoding:` line. The RFC allows it, and it can disguise a coding | 400 for an empty list element and for a second line ([framing rules](../../spec/FRAMING.md#what-about-values-that-almost-parse)) |

After those fixes, 15,000 inputs from each of seeds 1 and 2 gave no difference.

## Does it catch a broken parser?

`python evidence/check-fuzz.py` removes one parsing rule from a copy of one library, builds it, and runs the fuzzer against that build and the two unaltered servers. It does this for 13 rules in each of C#, Blood and Rattle: a bare LF as a line end, any two bytes after chunk data, codings after `chunked` ignored, a field line that starts with a space, a body that ends at the last chunk size, a second `Transfer-Encoding` line, an empty `Transfer-Encoding` element, a chunk extension, a repeated `Content-Length`, a 505 with no text, 400 for a target that is too long, two credentials in one field, and quotes ignored in credentials.

The fuzzer reports each of the 39 within 4,000 inputs of seed 1. For each one the checker requires that the altered server is the odd one out, and that the shortened input breaks the rule that was removed. The unaltered copy of each language gives no difference. [The table](../../evidence/MUTATION.md#altered-builds-in-three-languages) lists every altered build and what caught it.

## What this does not show

- **Some rules are out of its reach.** The grammar never writes an empty host label, 101 field lines, 64 KiB of them, or a method of 8,192 bytes. The [framing edge test](../library/framing_edges.py) catches those altered builds in all three languages.
- **The altered Rattle builds come from rustc**, not from the native compiler, so they carry no verdict.
- **A mistake all three share is not found.** The servers are compared only with each other. The [RFC tests](../library/rfc9112.py) and the [CVE tests](../library/cve_public.py) hold them to an outside standard.
- **The grammar is ours.** Inputs it cannot make are not tried. It has no coverage feedback.
- **Only requests.** Our clients' reading of responses is not fuzzed.
