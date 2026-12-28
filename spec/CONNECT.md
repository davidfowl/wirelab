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

Apache httpd and Tinyproxy answer with `HTTP/1.0 200` and no `Connection` field. [That opens the tunnel](START-LINES.md#http10-replies) without the setting.

## Can a CONNECT setting change an Upgrade?

Suppose a connection to a known proxy has compatibility enabled. The application sends a GET offering `chat/Ab`. The peer sends the following head, then opaque bytes beginning with `00 ff`.

```http
HTTP/1.1 101 Switching Protocols
Connection: close
Connection: keep-alive, UpGrAdE
Upgrade: ChAt/Ab

```

The offered and selected protocols match. The second Connection field adds options. It cannot erase `close` from the first. Under our single-layer policy the client has to retire. Only a successful **CONNECT** admits the exception. A field containing `x-close` would be a different token.

We tested a change that lets the option cover a 101. The original handoff cases exercised Upgrade with the option off. The initial compatibility cases exercised CONNECT with it on. Neither checked the combination below.

| Request | Setting off | Setting on |
|---|---|---|
| CONNECT with a closing 200 | Retire | Transfer |
| GET with a closing, otherwise valid 101 | Retire | **Retire** |

The [new observer](../conformance#scope-the-close-exception) crosses both settings with both intents for every status from 100 to 599. It checks single-byte reads and a coalesced read carrying the protocol prefix. For a closing 103, it appends a valid final head. A reader that skips the 103 can now be distinguished from a reader that retires. Ending the input at the 103 would let both readers report failure.

[ClosePolicy.tla](../tla/ClosePolicy.tla) models a sender, a relay and a client. The relay can deliver one or two complete heads at once. Five histories, two intents and two settings yield 144 reachable states. Weak fairness applies to the disjunction of forward steps. TLC checks ordering, safety, useful acceptance, progress and deadlock. Letting the option cover a 101 violates `Safe`. Remove that invariant and the altered model passes. The other three controls skip a closing 103, ignore framing on a 103 or refuse the allowed tunnel. The model assumes valid final protocol selection and abstracts individual bytes.

### Where can a wrong decision hide?

In C# and Blood we deliberately widened the exception to cover a closing 101. Both changed builds passed 3,805 prior handoff schedules and the 50 destination cases. The one-byte Upgrade test with compatibility enabled exposed both changes. The C# selector proof also passed, since we had changed a branch *before* the selector. The larger [compiled-code check](../lean/ConnectCloseIL.lean) rejected that branch.

The [native Rattle reader](../src/rattle/src/message.rs) already rejects every closing 1xx, including a 101. The [handoff caller](../src/rattle/src/client_handoff.rs) applies a second check. If a change hides the close flag only at that call, the reader still refuses the response first. The [first control](../evidence/check-rattle-upgrade.py) changed that caller and passed all 4,080 new schedules. The second also lets a closing 101 reach it. That build still passed all 3,805 prior handoff schedules and 50 destination cases. The same one-byte case that caught the C# and Blood changes caught it returning 101. [Lean](../lean/ConnectGate.lean) proves that the first change preserves the modeled decision and the second breaks it for a matching 101. Neither control modifies the verified helpers.

```mermaid
flowchart LR
    A[Closing 101] --> B{Reader rejects 1xx with close?}
    B -->|Yes| R[Retire]
    B -->|No| C{Caller preserves close?}
    C -->|Yes| R
    C -->|No| W[Wrong owner]
```

See [the commands and proof assumptions](../verification#what-reaches-the-switch-decision). An unchanged outcome after a mutation can mean that another check enforces the same rule. Find the first decision that actually observes the changed value.

## What do the checks establish?

| Layer | Evidence and limits |
|---|---|
| Portable rule | [Lean](../lean/ConnectPolicy.lean) proves the final decision for any status, preserves the strict rule outside the exception and gives the new owner the exact suffix for any partition of a modeled well-formed head. It assumes classified inputs and a gate satisfying the independent contract. |
| Native Rattle | [Six clauses](../src/rattle/outbound/src/lib.rt) determine the close veto. [Lean](../lean/ConnectGate.lean) checks their translation. Delete the positive exception and Rattle accepts ignoring the option. Lean proves both outcomes then satisfy the remaining clauses on the closing 200. The [composition](../lean/ConnectGate.lean) also uses the eleven handoff clauses. The caller still has to pass the real close flag into the first helper and its result into the second. |
| Blood | The [IR check](../verification/blood_handoff.py) follows the options pointer from exchange into all three parser specializations and extracts both unsigned bounds in the caller. [Lean](../lean/BloodHandoffAgreement.lean) composes the interpreted veto and gate. Changing only the caller to exclude 299 preserves the helper proof and breaks the composition. The compiler layout, field meanings and translation are trusted. |
| .NET 11 | The [destination check](../lean/ConnectDestination.lean) evaluates the two extracted loads for arbitrary byte lists. The [close check](../lean/ConnectCloseIL.lean) recognizes 102 bytes before the 46-byte Upgrade selector and checks both success paths reach the same epilogue. The [extractor](../verification/connect_close.py) checks the two async call sites. We trust reflection, async state capture, classification, option getters, the CIL interpretation and runtime. |
| Interleavings | [Connect.tla](../tla/Connect.tla) starts after one completed batch. One proxy, two addresses, four final statuses, two close values, two policies and one queued origin event give 110 reachable states. Weak fairness of enabled work excludes infinite stuttering. TLC checks progress, deadlock, destination, boundary, refusal and acceptance. Each of five altered decisions maps to a socket case. Removing Destination admits the wrong Host. The model abstracts parsing, interim responses, queue sizes and I/O failure. |
| Wire | [50 destination cases](../conformance#choose-a-connect-destination) and [4,080 close schedules](../conformance#scope-the-close-exception) per client are separate report entries. The [nginx comparison](../comparison/connect) tests all nine pairings in both modes. These are development builds on loopback. |

This is a compatibility finding. It adds no CVE to the [case ledger](../evidence/CASES.md). Proxy authentication, retry after a challenge, general forwarding and TLS negotiation are outside this experiment.
