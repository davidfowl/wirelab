# A final response can arrive before the request is complete

The [Go transport tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport_test.go#L1228-L1250)
expect a body after an early 200 or 500 when the connection stays open.
The [implementation](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L2155-L2176)
suppresses the send if either party requested close. The difference matters
because an outstanding request still occupies the byte stream. See
[Go issue 67555](https://go.dev/issue/67555) and [change 591255](https://go.dev/cl/591255).

Our upload client requests close and waits for permission. After a
final without permission, it closes, sends no payload and reports a failed
upload even for 200. A general client could surface that response to
the caller. The echo command has no evidence that the server received
the content. This policy only covers the period before a grant.
[After a grant](STREAMING-REFUSAL.md), a writer may already be active.

## Separate what each layer knows

* [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1)
  allows a final based on the head alone. [Section 15.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2)
  describes informational replies. The limit of 16 is our resource policy.
  A 101 ends this client's exchange. It never grants an upload.
* [RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3)
  requires the server to read the entire request body or close after its
  response. A client intending to reuse a connection must read the full
  response. A final status code alone establishes neither boundary.
* [Lean](../lean/ExpectPool.lean) constructs a trace satisfying the
  translated Rattle clauses for any list of 102–199 statuses followed
  by a final and an arbitrary suffix. It proves every such trace
  authorizes zero sends, even if 100 appears later. The driver's result
  agrees for the restricted CIL and Blood IR models. The trace can stop
  at the quota before the final. The positive control removes 200 from
  103, 200, 100 and now gets one grant. See [proof output](pool-proof.log)
  and [native Rattle controls](native-grant.log). Parsers, transport
  scheduling and runtime semantics remain outside this theorem.
* [The proxy model](../tla/ExpectPool.tla) starts after both heads have
  been sent. At a complete final it freezes the body counts and releases
  each link separately. Its conservative rule requires evidence of
  consumption. A proxy usually cannot observe what an origin has read.
  Closing when in doubt implements the safe fallback. This model omits
  draining after the response, faults, timeouts and actual pool code.

## What ran

[The TLC runner](../tla/check-pool.py) tracks three units of request
content. It explores every ordered triple of received, forwarded and
consumed counts with two independent close flags and either release
order. Under weak fairness of a step, both decisions must finish.
[The run](pool-tlc.log) explored 400 states. Its 80 terminal decisions
matched a separately enumerated table. Four changes each broke the
intended invariant. They allowed premature front reuse, substituted
proxy receipt or forwarding for origin consumption, or ignored explicit close.
The runner turns each of the 80 terminal rows into a closed proposition
checked by Lean. PoolView.meaning relates that check to exact eligibility.
This checks the projected rows. The extractor, state exploration and
correspondence with live code remain trusted or open.

## What can the proxy know?

In the forwarding control, TLC reached a state with three units received,
three forwarded, zero consumed and a complete final response. Change
only consumption to three and the proxy sees exactly the same local
counts and close flag. The two histories require different choices
under a rule that permits reuse exactly when consumption is complete
and the peer allows persistence.

[PoolView.noExact](../lean/PoolView.lean) proves the ambiguity for every
positive size. PoolView.strongest characterizes the most permissive safe
rule given only these observations. It permits an empty body when close
is absent. Treating an early final as an acknowledgment would silently
add a premise.

This is a deliberately stronger criterion than HTTP persistence in
general. The model freezes consumption at the final. It allows no future
drain, no acknowledgment of consumption and no guarantee about what a
peer will do next. The proof does **not** imply that every nonempty
HTTP request requires a new connection. The [follow-up model](AFTER-FINAL.md) allows the client to finish sending and the origin to drain or close, with ordered processing of the next request.

[The direct endpoint checks](../tests/models/pool_checks.py) hold a nonempty input
pipe open while returning 200, 417 or 500 after 0, 1, 15 or 16 hints,
with and without response close. They require EOF without a body,
empty output and failure. The origin tests send POST to a route
that refuses it, cutting fixed and chunked bodies at every byte boundary.
At the complete boundary they append another request. The test requires
exactly one 405, zero content and closure. These are [72 client and 54
origin exchanges](pool-wire.log). They exercise direct endpoints only.

[A separate streaming experiment](../spec/STREAMING.md#a-200-head-before-the-first-request-byte-of-content) lets the origin keep reading after the 200 head. The response body remains open during that experiment.

## How the ledger changed

The [additional screen](interim_screen.py) checks titles and English
descriptions for Expect, interim responses, Early Hints and related
wording. Of [24 hits](interim-screen.json), 16 were new to the previous
union. The [ledger](CASES.md) now maps 24 selected records out of 1,490
candidates. The equal numbers of hits and ledger entries are coincidental.
Four of the hits were selected here.

| Record | Question it adds |
|---|---|
| CVE-2008-2364 | How much work can one sequence of informational responses cause? The client's grant cap leaves proxy forwarding and memory use open. |
| CVE-2024-24791 | What happens to a body after a final when a Go client expects to reuse the connection? |
| CVE-2025-55702 | Has the proxy actually consumed the client's request? |
| CVE-2025-31699 | Does the origin still expect bytes even when the proxy has the entire request? |

The last two are distinct obligations in the [Apache Traffic Server notice](https://lists.apache.org/thread/r95dq29ywcd1f4x30snxlqmb12z4s4kc).
No historical incident has an end-to-end prevention proof.

From the project root, after a native build, run the following checks.

```sh
source env.sh
python evidence/case_index.py --check
python tla/check-pool.py
RATTLE_EXE=src/rattle/bazel-bin/wire python -m tests.models.pool_checks
bash verification/prove.sh
```

To regenerate the supplementary bibliography from the pinned local
archive, run `python evidence/interim_screen.py ../scratch/cves.zip`.
