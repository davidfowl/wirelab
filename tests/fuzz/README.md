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

`python -m tests.fuzz.differential csharp --record FILE` saves the replies of one server, once it agrees with the other two. `--against FILE` then compares a later build with them in a few seconds. [The blind faults](../../evidence/MUTATION.md) use this.

`python evidence/check-fuzz.py` removes one parsing rule from a copy of one library, builds it, and runs the fuzzer against that build and the two unaltered servers. It does this for 13 rules in each of C#, Blood and Rattle: a bare LF as a line end, any two bytes after chunk data, codings after `chunked` ignored, a field line that starts with a space, a body that ends at the last chunk size, a second `Transfer-Encoding` line, an empty `Transfer-Encoding` element, a chunk extension, a repeated `Content-Length`, a 505 with no text, 400 for a target that is too long, two credentials in one field, and quotes ignored in credentials.

The fuzzer reports each of the 39 within 4,000 inputs of seed 1. For each one the checker requires that the altered server is the odd one out, and that the shortened input breaks the rule that was removed. The unaltered copy of each language gives no difference. [The table](../../evidence/MUTATION.md#altered-builds-in-three-languages) lists every altered build and what caught it.

## What this does not show

- **Some rules are out of its reach.** The grammar never writes an empty host label, 101 field lines, 64 KiB of them, or a method of 8,192 bytes. The [framing edge test](../library/framing_edges.py) catches those altered builds in all three languages.
- **The altered Rattle builds come from rustc**, not from the native compiler, so they carry no verdict.
- **A mistake all three share is not found.** The servers are compared only with each other. The [RFC tests](../library/rfc9112.py) and the [CVE tests](../library/cve_public.py) hold them to an outside standard.
- **The grammar is ours.** Inputs it cannot make are not tried. It has no coverage feedback.

# Do the three clients read the same response the same way?

`responses.py` does the same for our clients. It writes responses instead of requests, and serves each one from a scripted peer to the public C#, Blood and Rattle client examples.

```sh
python -m tests.fuzz.responses --seed 1 --cases 1500
```

The grammar makes status lines, 1xx replies before the final one, field sections, every form of `Content-Length` in the request grammar, chunked bodies with extensions and trailers, bodies that end when the connection closes, and replies to HEAD, 204, 205 and 304. About one input in ten puts one thing next to a limit the clients share, such as a line of 8,192 bytes, 100 fields, a head of 64 KiB or 16 interim replies. Some inputs hold two responses, either both at once or the second one after the client asks again. About a third are damaged.

## What it compares in a client

| Check | A failure means |
|---|---|
| What each client prints for every reply it takes: status, fields, trailers and body | The clients disagree on what the response says. |
| Whether the client sends a second request on the same connection, and how it exits | They disagree on where the response ended or on whether the connection may be used again. |
| The first response whole and in pieces, per client | A client's answer depends on how the bytes arrive. |

A difference is asked again before it counts, and shrunk before it is printed. The clients read 8 KiB at a time, and our peer sends the end of the stream together with the last byte, so the result does not depend on timing. An input is served again with a longer wait if a client was only slow.

## What it found in the clients

| Finding | Fix |
|---|---|
| When a response ended at a multiple of 8,192 bytes, all three clients took a waiting extra response as the reply to the next request | Each client [looks at the socket](../../spec/CONNECTIONS.md#what-if-the-peer-sends-a-reply-nobody-asked-for) before it uses a connection again ([#185](https://github.com/davidfowl/wirelab/issues/185)) |
| All three skipped empty `Transfer-Encoding` elements and took equal lengths twice | [Both are refused](../../spec/FRAMING.md#the-same-rule-for-responses), as in a request ([#186](https://github.com/davidfowl/wirelab/issues/186)) |

The three clients did not differ from each other in any input we have run. After the fixes that was 1,500 inputs from each of seeds 1 to 4, and before them 3,000 from each of seeds 4 to 7. Both findings were in all three clients, and came from reading the inputs they took.

## Does it catch a broken client?

`python evidence/check-fuzz-clients.py` builds 22 altered clients, twelve in C#, five in Blood and five in Rattle. Among them are a bare LF as a line end, any two bytes after chunk data, a body that ends at the last chunk size, a second request after `Connection: close`, a 205 read as if it could have no content, and the last of two lengths. The fuzzer reports each within 1,500 inputs of seed 1, and reports nothing when all three are unchanged copies. The Rattle copies are built with `rustc` and carry no native verdict.

## What the client runs do not show

- **A mistake all three share is not found.** That is how both findings above stayed hidden from the comparison. The [reuse test](../library/client_reuse.py) and the [framing test](../library/client_framing.py) hold the clients to fixed answers.
- **Only the buffered send is fuzzed.** Pipelines, downloads, uploads, upgrades and tunnels have [their own tests](../library/README.md).
- **One client process per input.** Starting it takes most of the time, so the budget is smaller than for the servers.
