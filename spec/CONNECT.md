# Which address belongs in CONNECT?

A client has just sent HEAD and GET to `proxy.test:8080`. Both replies are complete and the connection is idle. Now ask that proxy to open a tunnel to `origin.test:443`. Which of the two addresses will the serializer put in `Host`?

```http
CONNECT origin.test:443 HTTP/1.1
Host: origin.test:443

```

We deliberately changed the C# serializer to put `proxy.test:8080` in `Host`. **All 3,805 existing handoff schedules still passed.** Those checks exercised the configured destination. Both expressions returned the same value on every CONNECT they sent. The [new observer](../conformance/tunnel.py) caught the change as soon as it supplied two different addresses.

## Separate the transport peer from the destination

[RFC 9112 §3.2.3](https://www.rfc-editor.org/rfc/rfc9112#section-3.2.3) requires a destination host and port on the request line. [§3.2](https://www.rfc-editor.org/rfc/rfc9112#section-3.2) derives Host from the target URI authority. The distinction matters. The RFC example starts with `http://www.example.com`, puts `www.example.com:80` in the request line and sends `Host: www.example.com`. The URI omitted the port.

Our [explicit destination APIs](../examples/client#choosing-a-tunnel-destination) take an authority with the port already present. For this input, copy the validated destination to both places, preserving brackets, case and port spelling. No URL parser infers a port. Reject an invalid destination locally, before writing, and keep the old authority usable. After an attempted exchange the caller can never use the HTTP handle again.

```mermaid
sequenceDiagram
    participant C as Public client
    participant P as nginx
    participant O as Example origin
    C->>P: HEAD /1 and GET /2
    P-->>C: 204 then 204
    C->>P: CONNECT destination, Host destination
    P->>O: Open TCP connection
    P-->>C: 200 OK, Connection close, blank line
    alt Default policy
        C->>P: End connection
    else Known proxy with compatibility enabled
        C->>O: HEAD, chunked POST, GET through tunnel
        O-->>C: Three replies then EOF
    end
```

## Why did every client refuse a working tunnel?

The [nginx tunnel module](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_tunnel_module.c#L278-L309) turns off HTTP keep-alive and switches the upstream to relay mode. Its [header filter](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_header_filter_module.c#L575-L578) emits `Connection: close`. Its [test](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/tunnel.t#L135-L171) uses the tunnel to fetch a resource. We observed the closing header on a live 200 and completed a GET through the same socket.

[RFC 9110 §9.3.6](https://www.rfc-editor.org/rfc/rfc9110#section-9.3.6) and [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) put the tunnel boundary immediately after the 2xx head. Framing fields cannot move it. [RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) also tells a client receiving `close` to stop sending requests and close after the response. We separate where HTTP ends from whether the application may retain the transport.

| Response to CONNECT | Default | Known proxy with compatibility enabled |
|---|---|---|
| Closing 103, even if a 200 follows | Retire | Retire |
| 2xx without close | Transfer | Transfer |
| 2xx with close | Retire | Transfer |
| 101, 3xx, 4xx or 5xx | Retire | Retire |

**The opt-in is an interoperability exception to the strict reading of §9.6.** Enable it only for a known peer. It never permits reuse, never changes Upgrade and cannot promise that a peer will keep its end open. A transfer includes bytes fetched past the terminating LF, in order, exactly once. The next protocol owns them.

## What do the checks establish?

| Layer | Evidence and limits |
|---|---|
| Portable rule | [Lean](../lean/ConnectPolicy.lean) proves the final decision for any status, preserves the strict rule outside the exception and gives the new owner the exact suffix for any partition of a modeled well-formed head. It assumes classified inputs and a gate satisfying the independent contract. |
| Native Rattle | [Six clauses](../src/rattle/outbound/src/lib.rt) determine the close veto. [Lean](../lean/ConnectGate.lean) checks their translation. Delete the positive exception and Rattle accepts ignoring the option. Lean proves both outcomes then satisfy the remaining clauses on the closing 200. The caller still has to derive the right arguments. |
| Blood | The [IR check](../verification/blood_handoff.py) matches the new close branch and gate operands in three compiler specializations. The existing proof covers the gate given its effective close flag. Slot meanings and the semantics of the added branch remain assumptions. |
| .NET 11 | The [extractor](../evidence/check-connect.py) checks the public call, async argument loads and pinned Release serializer shape. [Lean](../lean/ConnectDestination.lean) evaluates the two extracted loads for arbitrary byte lists. The original selects the destination twice. The changed build disagrees whenever the addresses differ. The extractor, validation, encoding, buffer writes and runtime remain trusted. |
| Interleavings | [Connect.tla](../tla/Connect.tla) starts after one completed batch. One proxy, two addresses, four final statuses, two close values, two policies and one queued origin event give 110 reachable states. Weak fairness of enabled work excludes infinite stuttering. TLC checks progress, deadlock, destination, boundary, refusal and acceptance. Each of five altered decisions maps to a socket case. Removing Destination admits the wrong Host. The model abstracts parsing, interim responses, queue sizes and I/O failure. |
| Wire | [50 cases per client](../conformance#choose-a-connect-destination) include a withheld final LF, closing 103, explicit port spelling, line limits and retry after local validation. The [nginx comparison](../comparison/connect) tests all nine pairings in both modes. These are development builds on loopback. |

This is a compatibility finding. It adds no CVE to the [case ledger](../evidence/CASES.md). Proxy authentication, retry after a challenge, general forwarding and TLS negotiation are outside this experiment.
