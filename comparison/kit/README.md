# Our conformance kit on production servers

[Comparisons](../README.md) / **Conformance kit**

We run the server side of the [conformance kit](../../conformance) on loopback and record the first difference per schedule. We also track what the kit needs from an unfamiliar server and where it stops observing too soon.

| Server | Build | Schedules | Same | Details differ | Decision differs |
|---|---|---:|---:|---:|---:|
| Go net/http | go1.27.5 | 410 | 192 | 203 | 15 |
| Node node:http | v22.24.0 | 410 | 67 | 232 | 111 |
| nginx | 1.31.12, built from the [pinned source](../boundary/build-nginx.sh) | 327 | 55 | 148 | 124 |
| Kestrel | ASP.NET Core 11.0.1 | 410 | 241 | 3 | 166 |

**Read these as counts of observations.** The profiles include our own policies, such as an empty 400, and one behavior can account for many schedules. Read the differences instead.

- **Same** means the kit’s check passes.
- **Details differ** means the wire check saw the same statuses, non-error content and completeness. It groups orderly EOF and TCP reset as closed, and records resets separately. Error pages, fields or lengths can differ.
- **Decision differs** means the wire check saw a different outcome or a scripted check stopped early.

Go, Node and nginx ran on one Linux x86-64 machine. Kestrel ran separately on Linux x86-64 with the .NET 11 SDK. The results record the loaded Kestrel assembly version. The installed Go, Node and Kestrel builds differ from the [source revisions](../../evidence/sources.lock) used for reading code and tests.

The wire profiles compare status, body, completeness and closure after the first mismatch. A mismatch can hide a later field difference. For scripted profiles a decision difference means the script stopped at the reported step. Later steps in that run remain unobserved. A [separate shutdown run](#why-a-reset-can-hide-a-result) can show what happens under a different release order. A finding calls for review and does not by itself establish a protocol violation.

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

The Go, Node and nginx observations come from the [original comparison](https://github.com/davidfowl/wirelab/commit/a119897). The saved records were rechecked offline when Kestrel was added.

**Request line policy.** Node and nginx accept repeated spaces in the request line. RFC 9112 §3 lets a recipient do that and warns that two recipients can then read the line differently. Kestrel accepted an extra space or a tab specifically between the target and version. We require single spaces.

[differences.json](differences.json) classifies the first difference on each schedule and links the relevant rules and available source evidence.

## Run it

```sh
bash comparison/boundary/build-nginx.sh comparison/sources/nginx /tmp/nginx
python comparison/kit/compare.py --nginx /tmp/nginx/objs/nginx --kestrel --results /tmp/http11-results
```

Without options the runner selects Go and Node. Use `python comparison/kit/compare.py --kestrel Kestrel` for Kestrel alone with the .NET 11 SDK. Check the archived [results](results) without building any server with `python -m unittest discover -s comparison/kit` from the repository root.

The runner checks every expected schedule appears exactly once. The command fails if a difference has no entry in differences.json, has more than one, or if an entry matches nothing. So a server that fixes a finding shows up as a failure here. [test_compare.py](test_compare.py) checks the comparison itself without any server.

## How Kestrel behaves

- **Version handling.** Both `HTTP/1.2` and lowercase `http/1.1` got 505. Our profile expects 1.1 semantics for the first and 400 for the second. [RFC 9110 §2.5](https://www.rfc-editor.org/rfc/rfc9110#section-2.5) recommends accepting a higher minor. The [pinned parser test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpParserTests.cs#L262-L277) expects 505 for [both inputs](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/shared/test/HttpParsingData.cs#L402-L410). We read those tests and ran our own schedules.
- **Incomplete uploads.** Kestrel closed without a response at 29 small body cuts, 14 larger cuts and 28 streaming cuts. [RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8) allows this. The kit's 400 is a stronger local policy. [Kestrel's source](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1MessageBody.cs#L244-L256) explicitly closes before throwing.
- **Response writes.** After a rejected oversized write, a smaller retry finished the declared response and the connection closed. Our rule makes the write failure terminal. The HTTP/1.1 response trailer API was unavailable, so the [adapter](kestrel/Program.cs) used its fixed-length fallback. The request trailer check still ran.
- **Shutdown.** The [fixture](kestrel/Shutdown.cs) sets a three-connection limit and imposes the requested absolute body deadline with a handler timer. Kestrel owns graceful stop and the transport. The timer demonstrates an application policy. It cannot establish a default Kestrel guarantee.

Of the 24 shutdown schedules, three matched. Fourteen stopped at a reset on the partial next head, one at a reset on a paused stream and four at a reset when the adapter aborted the oldest reader. The last two observed a write complete where the kit expected interruption. Kestrel [can suppress request cancellation](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.cs#L920-L931) on a final fixed-length write. These observations establish neither delivery nor loss of the remaining bytes.

### What changed on replay

The first full replay of [8ccfe7f](https://github.com/davidfowl/wirelab/commit/8ccfe7f) failed classification on one of 410 schedules. On `requestBody: drain fixed EOF after 1`, the archived run saw EOF while reading the expected 400. The replay saw `[Errno 104] Connection reset by peer`. That message lost the step, so we could not attribute it to a status read. The only other change was which writer reported completion first in `shutdown.writers.expire`.

The [observer](../../conformance/request_body.py) now records a reset during the status read separately from a reset after the response. The [control](test_compare.py) requires the original unlocated reset to stay unexplained. A focused replay of all 48 streaming request schedules saw orderly EOF on all 28 truncated uploads. The new status-reset path was exercised with a test double. The [original records](https://github.com/davidfowl/wirelab/tree/be39f6c/comparison/kit/results) preserve the first comparison.

### Why a reset can hide a result

In `shutdown.held.finish` the test has three connections. It waits for the first two to close before it tells the handler on the third one to finish.

```mermaid
sequenceDiagram
    participant T as Observer
    participant I as Idle connection
    participant P as Partial next head
    participant H as Active handler
    H-->>T: Request entered and paused
    T->>T: Begin graceful stop
    I-->>T: Orderly EOF
    P-->>T: TCP reset
    Note over T,H: Strict run ends before release
    Note over T,H: Fresh process with the same three requests
    T->>H: Release as soon as draining begins
    H-->>T: Complete reply
    I-->>T: Orderly EOF observed
    P-->>T: Reset observed
```

The strict run cannot answer whether the handler would have finished. We now run a second process when a waiting connection fails its EOF check. We change the release order, keep the original time budgets and record each peer before restart. The diagram shows the order of observations. It makes no claim about the order of TCP events.

The original verdict stays in `observed`. The [second run](../../conformance#when-a-waiting-connection-hides-the-active-reply) has its own `followUp` record. The [controls](../../conformance/test_runner.py) distinguish a complete four-byte body from a three-byte prefix after the same reset. The comparison rejects an explanation if a previously recorded follow-up disappears or changes.

#### What happened on the active connection?

Kestrel 11.0.1 had 14 strict partial-head resets. In all 14 [follow-ups](results/kestrel.json), the idle connection closed cleanly and the partial-head connection reset. The active connection tells a different part of the story.

| Follow-up | Count | What the active client saw | What the fixture reported |
|---|---:|---|---|
| Release on draining | 6 | All six responses completed, including the 16 MiB write. | The host reached its grace deadline in every case. |
| Wait through expiry or a body deadline, excluding the paused writer | 7 | The active connection reset where the profile required orderly EOF. | The active check stopped before verifying the final host report. |
| Keep the writer paused through expiry | 1 | Reading the queued response after stop ended in a reset. | The handler's write completed and the host timed out. |

A successful write, a complete response at the client and a clean host shutdown are three distinct observations. The [fixture](kestrel/Shutdown.cs) now reports write completion even when the host reaches its grace deadline. A reset alone cannot establish how many bytes arrived. The 14 follow-ups add evidence to the original rows and leave the 410-schedule denominator unchanged.

## What the kit asks that these servers cannot give

| Gap | What we did | What the kit could do |
|---|---|---|
| An early reset hides later events on the same run. | Kept the strict failure and recorded all three peers under a second release order. | Compare both orders on more builds. |
| The runner stops at the first mismatch. An error page then hides everything after it. | compare.py runs every schedule and separates details from decisions. | Offer this in the kit's own runner. |
| The shutdown profile stops at the first client that stays connected. On Node a half-sent request head hides what happens to 12 paused requests. The message says "inconclusive", although it happens every time. | Recorded as a gap. The paused requests are untested. | Check the half-sent head in a schedule of its own. |
| Four staggered reader schedules and three trailer schedules send content and half a trailer together, then wait for the handler to see the content. | Recorded as a Go finding. The deadlines behind it are untested on Go. | Send the trailer after the handler reports the content. |
| `stream.tail-short` needs an API that takes a length and a trailer together. Go and Node have none. | Recorded as allowed. | Mark that schedule optional. |
| The admission profile needs a shared budget for request bodies that refuses before 100 Continue. None of these servers has one. | Not run. | Keep it optional. |
| The server handoff profile needs the library to decide who may switch protocols. Go and Node give the application the raw connection, so the profile would grade our adapter. | Not run. | Split out the part any server can pass: no byte lost or repeated at the handover. |
| Eight of the ten pressure schedules need a fixed connection limit. Go, Node and Kestrel have no fixed limit in the pressure adapters. | Ran the two that do not. | Nothing. |
| nginx has no handler, so nothing can pause, stream or report a trailer. | Ran the profiles a configuration can serve. | Nothing. A module would test our module. |
