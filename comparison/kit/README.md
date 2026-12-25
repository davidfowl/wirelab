# Our conformance kit on production servers

[Comparisons](../README.md) / **Conformance kit**

We point the server side of the [conformance kit](../../conformance) at servers people run in production, and explain every difference. This tests two things at once: how those servers behave, and whether our kit is usable on a server we did not write.

| Server | Build | Schedules | Same | Details differ | Decision differs |
|---|---|---:|---:|---:|---:|
| Go net/http | go1.27.5 | 410 | 192 | 203 | 15 |
| Node node:http | v22.24.0 | 410 | 67 | 232 | 111 |
| nginx | 1.31.12, built from the [pinned source](../boundary/build-nginx.sh) | 327 | 55 | 148 | 124 |
| Kestrel | **not run** | | | | |

**These counts are not scores.** The profiles include our own policies, such as an empty 400, and one behavior can account for many schedules. Read the differences instead.

- **Same**: the kit's own check passes.
- **Details differ**: same statuses, content and close. A field, a length or an error page differs from what the profile asks.
- **Decision differs**: the server accepted, refused, answered or closed differently.

All runs used default settings on loopback, on one shared Linux x86-64 machine. The installed Go and Node are different revisions from the [pinned sources](../../evidence/sources.lock) that the links below point to.

## Findings

| Server | What happens | Rule |
|---|---|---|
| Node | A handler that sends less than its `Content-Length` leaves the connection in use. The client reads the start of the next reply as the missing content. Node has a check, `strictContentLength`, which is off by default. | [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) |
| Node 22.24.0 | `server.close()` cuts a response whose handler has finished but whose bytes are still being sent. About 3.8 of 16 MiB arrived. **The [later pinned source](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/server.js#L854-L862) waits for the bytes.** We read that fix and did not run it. | [RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8) |
| Node | `server.close()` also turns off the head and request timeouts, so a stalled upload lives until the host closes it by force. The [later source](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/server.js#L725-L729) still clears that timer. | Progress |
| Node | `server.close()` waits for a client that has sent only part of its next request head. | Progress |
| Node | A pipelined GET can run before the POST ahead of it has read its body. Replies stay in order. | [RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2) |
| Node | HTTP/1.2 gets 400. | [RFC 9110 §2.5](https://www.rfc-editor.org/rfc/rfc9110#section-2.5) |
| Go | An early reply that says `Connection: close` does not close until the rest of the upload arrives. There is no deadline by default. | [RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) |
| Go | A content byte that arrives together with the last chunk reaches the handler only when the trailers end. | Progress |
| nginx | `GET / ` with no version is served as HTTP/0.9, with no status line. | [RFC 9112 §3](https://www.rfc-editor.org/rfc/rfc9112#section-3) |
| nginx | HTTP/1.11 is served. | [RFC 9112 §2.3](https://www.rfc-editor.org/rfc/rfc9112#section-2.3) |

The Node and Go findings also reproduce without the kit: [node/findings.mjs](node/findings.mjs) and [go/findings.go](go/findings.go). None has been reported upstream. We have not searched the upstream trackers for them.

**Where we are stricter on purpose.** Node and nginx accept repeated spaces in the request line. RFC 9112 §3 lets a recipient do that and warns that two recipients can then read the line differently. We require single spaces.

[differences.json](differences.json) has every difference, including the allowed ones, with its reason, RFC section and source lines.

## Run it

```sh
bash comparison/boundary/build-nginx.sh comparison/sources/nginx /tmp/nginx
python comparison/kit/compare.py --nginx /tmp/nginx/objs/nginx
```

This takes a little over two minutes. Leave out `--nginx` to run Go and Node only, or name the servers to run. `--kestrel` adds Kestrel and needs the .NET SDK. `--results DIR` writes one row per schedule. The runs above are in [results](results).

The command fails if a difference has no entry in differences.json, has more than one, or if an entry matches nothing. So a server that fixes a finding shows up as a failure here. [test_compare.py](test_compare.py) checks the comparison itself without any server.

**Kestrel still needs a run.** [Its adapter](kestrel/Program.cs) covers three profiles and has never been compiled. Its differences are not recorded, so the first run will list them all as unexplained.

## What the kit asks that these servers cannot give

| Gap | What we did | What the kit could do |
|---|---|---|
| The runner stops at the first mismatch. An error page then hides everything after it. | compare.py runs every schedule and separates details from decisions. | Offer this in the kit's own runner. |
| The shutdown profile stops at the first client that stays connected. On Node a half-sent request head hides what happens to 12 paused requests. The message says "inconclusive", although it happens every time. | Recorded as a gap. The paused requests are untested. | Check the half-sent head in a schedule of its own. |
| Four staggered reader schedules and three trailer schedules send content and half a trailer together, then wait for the handler to see the content. | Recorded as a Go finding. The deadlines behind it are untested on Go. | Send the trailer after the handler reports the content. |
| `stream.tail-short` needs an API that takes a length and a trailer together. Go and Node have none. | Recorded as allowed. | Mark that schedule optional. |
| The admission profile needs a shared budget for request bodies that refuses before 100 Continue. None of these servers has one. | Not run. | Keep it optional. |
| The server handoff profile needs the library to decide who may switch protocols. Go and Node give the application the raw connection, so the profile would grade our adapter. | Not run. | Split out the part any server can pass: no byte lost or repeated at the handover. |
| Eight of the ten pressure schedules need a fixed connection limit. Go and Node have none by default. | Ran the two that do not. | Nothing. |
| nginx has no handler, so nothing can pause, stream or report a trailer. | Ran the profiles a configuration can serve. | Nothing. A module would test our module. |
