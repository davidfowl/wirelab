# Who sends the next byte?

A client sends an accepted `POST /echo` with `Expect: 100-continue` and waits.
If the server waits for content before granting permission, neither peer
can move. Sending everything in one write misses that failure.

[The model](ContinuePipeline.tla) follows [the loopback observer](../conformance/continue_pipeline.py).
[RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1)
permits a client to stop waiting. We deliberately withhold the body until
the entire 100 response arrives. This profile excludes final refusals.
The client queues a closing `GET /health` directly after the encoded body.
[RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires the final responses to follow request order. We use a known echo
handler and never retry the POST.

## What is checked?

The eight initial states combine two applications, two encodings and
the presence or absence of Expect. Each trace covers one TCP connection.
The POST head and the GET occupy one unit each. Between them the model
counts either three fixed bytes or 18 chunked bytes, including the zero
chunk and final blank line. Delivery may advance by any nonempty prefix
of the queued request, including one spanning both messages. The server
consumes one body byte at a time.

The interim response has two observable parts, its status and its end.
Each complete final response is one symbol. Both applications must echo
`a\x00b` with 200. The fixture then returns 200 with `ok\n`, while Hello
returns 404 with `Not found`. EOF is a separate observation. The observer
checks the actual bytes and fields. TLC assumes these symbols faithfully
identify them. Splitting writes does not prescribe socket read sizes.

| Controlled change | What detects it |
|---|---|
| Wait for body before 100 | Deadlock after the head, with no response |
| Send body after just the status line | `Granted` |
| Send a duplicate 100 | `Ordered` at the third observation |
| Emit the echo one encoded byte early | `Boundary` |
| Substitute the other application or end before the GET response | `Ordered` |

The wait counterexample has `queued = delivered = consumed = 1`,
`stage = "grant"`, `seen = 0` and an empty response queue. In the socket
check this corresponds to the observer timing out while withholding
the body. A real timeout alone cannot identify the server's internal state.

## Reproduce

With the pinned TLC 2.19 jar, run from the repository root.

```sh
jar=$(realpath "${TLC_JAR:-../scratch/tla2tools.jar}")
dir=$(mktemp -d)
cp tla/ContinuePipeline{.tla,.cfg,Wait.cfg} "$dir"
cd "$dir"
java -Xmx128m -cp "$jar" tlc2.TLC -workers 1 -seed 1 ContinuePipeline
java -Xmx128m -cp "$jar" tlc2.TLC -workers 1 -seed 1 -config ContinuePipelineWait.cfg ContinuePipeline
```

The baseline passed with 6,904 generated states and 1,090 distinct states.
The second command intentionally reports a deadlock at state 4 and exits
with code 11. Setting `Fault` to `"partial"` and removing `Granted` from the
baseline allows the premature send to pass in 1,606 distinct states.

Weak fairness of `Work` rules out infinite stuttering while work remains
enabled. Every work step advances a bounded counter or the server stage.
Only the completed exchange explicitly permits a self-loop. This establishes
eventual completion within the model under reliable FIFO delivery. It gives
no real-time bound and excludes proxy behavior, application stalls, resets
and timing out the wait for a grant.

[continue.vigil](../vigil/models/continue.vigil) asks the same question with deadlines: the server's own body deadline ends the wait with 408, and a client that gives up after a second is answered ten times too late.
