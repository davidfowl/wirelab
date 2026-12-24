# A 101, a clean exit and zero bytes

A client sends two requests on one connection, reads both replies, then upgrades to an echo protocol. It sends 262,171 bytes. The proxy logs the three expected responses. The process exits successfully. **How many bytes came back?**

In [one run](../comparison/upgrade/results.csv) the Blood client received zero through nginx. In another it received 262,144, just 27 bytes short. Both times the 101 was correct. We had confused the end of local input with completion of a two-way conversation.

## Reduce it to two bytes

[Go's half-close test](https://github.com/golang/go/blob/go1.27.5/src/net/http/httputil/reverseproxy_test.go#L1556) asks whether the other direction stays usable when one side stops sending. We borrowed that question and gave the origin one instruction. Wait for EOF before sending a reply.

```mermaid
sequenceDiagram
    participant C as Client
    participant P as Reverse proxy
    participant O as Echo origin
    Note over C,O: Both hops have completed the 101
    C->>P: 00 ff, then FIN
    P->>O: 00 ff, then EOF
    alt Preserve reverse direction
        O->>P: OK
        P->>C: OK, then EOF
    else End both directions
        P-->>C: EOF
        O--xP: OK has no return path
    end
```

The [Go 1.27.5 relay](https://github.com/golang/go/blob/go1.27.5/src/net/http/httputil/reverseproxy.go#L877-L927) copies in both directions. When a copy ends cleanly it tries to close just that write direction. The other copy can finish. Our client received `OK`.

[nginx 1.31.12](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_upstream.c#L3834-L3842) can finalize an upgraded request on client EOF when its client-to-origin buffer is empty. Nothing in that condition says the origin has finished replying. The client received EOF without `OK`.

[RFC 9110 §7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8) makes Upgrade hop by hop. [§15.2.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2.2) places the change of protocol immediately after the empty line ending the 101. The echo completion rule belongs to the next protocol. These results establish a deployment constraint. They give no basis for calling either proxy an HTTP violation or adding a CVE.

## Change the application rule

Our incremental echo origin returns bytes as it reads them. The client knows the size of its input. It can read while writing, wait for the full echo and for its sender to finish, then shut down its write side. It still checks for an extra byte. A short EOF fails. The [observer](../conformance/echo_relay.py) independently compares every returned byte with the original.

We added a counted mode to the [C#](../tests/library/csharp/HandoffProbe.cs) and [Blood](../tests/library/blood/handoff.blood) probes. [Native Rattle](../src/rattle/checks/handoff.rs) already waits for that many bytes. We kept the earlier mode for comparisons. The HTTP libraries have no knowledge of the echo length.

| Full echoes across three origins and three trials | Go reverse proxy | nginx |
|---|---:|---:|
| C# ends output at stdin EOF | 9/9 | 5/9 |
| Blood ends output at stdin EOF | 9/9 | 0/9 |
| C# waits for the count | 9/9 | 9/9 |
| Blood waits for the count | 9/9 | 9/9 |
| Native Rattle waits for the count | 9/9 | 9/9 |

[Run the comparison](../comparison/upgrade) and inspect the individual byte counts. Each trial checks HEAD, GET and Upgrade on one downstream connection. The short results depend on scheduling. These fractions describe one run.

## What does the proof say?

[Lean](../lean/EchoRelay.lean) starts with a prefix already received and a suffix still queued at FIN. Assume their concatenation is exactly the intended echo. The path can either preserve the suffix or discard it. **Both paths return the entire payload exactly when the received prefix has the full length.** The proof works for arbitrary lists of fragments. It composes with the [two-hop boundary theorem](../lean/Relay.lean). It assumes that the relay preserves order and the echo is truthful. The equal-length counterexample `00 00` in place of `00 ff` shows why a byte comparison is still necessary.

[TLC](../tla#when-can-the-client-send-fin) checks interleavings for two bytes. Early FIN can deliver no bytes or just the first. A repeated byte can satisfy every count. Removing the exact-output requirement admits all three changes. The [portable replay](../conformance#check-a-counted-echo) feeds these outcomes to each client. None of those checks proves the runtime or the whole I/O loop.

**Do not generalize the fix to every protocol.** In the two-byte reduction the origin waited for EOF. If the client also waits for the echo, neither can proceed. TLC reaches that deadlock. A protocol that needs EOF as its delimiter must require a path that preserves half-close or negotiate a different delimiter.
