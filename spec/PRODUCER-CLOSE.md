# What if the response producer fails after the first chunk?

The client had already received the expected bytes. It discovered [#53](https://github.com/davidfowl/wirelab/issues/53) by reading **one more byte**. Sometimes that read returned EOF. Sometimes Linux reported a reset.

```mermaid
sequenceDiagram
    participant C as Client
    participant S as HTTP listener
    participant P as Producer
    C->>S: GET /
    S->>P: Start response
    P->>C: 200 and a single chunk containing a
    C->>S: GET /next
    Note over S: No HTTP read is pending
    P-->>S: Throw
    alt Old listener
        S--xC: Close with unread input, possible reset
    else Corrected listener
        S-->>C: FIN without a final chunk
        Note over S: Discard late bytes until EOF, error or deadline
    end
```

## An orderly close can end an incomplete message

[RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) ends a chunked body with a zero chunk and the trailer section. A producer that fails after writing `1\r\na\r\n` must leave that terminator unsent. [§8](https://www.rfc-editor.org/rfc/rfc9112#section-8) makes the missing terminator or short fixed body observable as incomplete. The connection cannot carry a response to the next request. A clean EOF here still means the download failed.

[§9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) describes staged TCP closure. Our [local policy](TEARDOWN.md) expects clean EOF with one small queued request on a healthy loopback connection. HTTP cannot guarantee how the peer's TCP stack reports a close. A reset by itself does not establish a protocol violation.

## Who owns the stream?

The [producer](../src/csharp/HttpResponseBody.cs) invalidates its writer and waits for pending writes. The [session](../src/csharp/Application.cs) records the [exchange outcome](../src/csharp/ServerMetrics.cs) once. What happens next depends on who owns teardown.

| Owner | After an application failure during response output |
|---|---|
| [TCP listener](../src/csharp/Server.cs) | Return from HTTP processing. Shut down the send side. Discard late bytes within the existing drain deadline. Never parse the successor. |
| Caller of `ServeConnectionAsync` | Propagate the exception. Leave the stream and unread input with its owner, even for a real TCP stream. |

The listener used to skip its entire drain when the producer threw. Increasing the drain budget could never fix that path. The new decision uses the active response phase and the recorded application failure. It leaves protocol callbacks, transport failures and expired deadlines on their existing paths. A caller that requests no metrics gets the same behavior.

## Make the order repeatable

The portable [stream.abort](../conformance/cases.json) sends two requests in quick succession. Both can land in the same HTTP read buffer. In that case disposing the socket may leave no unread kernel input and the broken listener can pass.

The [controlled test](../tests/library/csharp/ProducerCloseChecks.cs) instead waits for the first chunk or fixed byte before sending the second request. Only then can the producer throw, return two bytes short or cancel itself. Every case checks the prefix around the variable date, absence of any suffix, one handler invocation and exactly one application failure. For the listener it keeps the client's sending side open through shutdown. For a borrowed stream it reads the queued request from that stream after the exception.

| Linux loopback observation | Original | Corrected |
|---|---:|---:|
| Independent repeated chunked case | 9 resets in 2,000 | 0 resets in 2,000 |
| Paused fixed producer, no successor | 32 clean EOFs in 32 | 32 in 32 |
| Paused fixed producer, successor sent before release | 0 clean EOFs in 32 | 32 in 32 |

The original adapter used the source at 16712cc. The new barrier also reproduced the reset after the drain change in 5053715. The independent replay used a precommit build with both changed source checksums matching e9cd9de. A separate rebuild at e9cd9de passed all six controlled cases and 2,000 further chunked repeats. See [the issue](https://github.com/davidfowl/wirelab/issues/53) for the repeat command.

These are observations. The client write completing does not prove kernel arrival or measure the number of discarded bytes. A peer can outlast a bounded drain. Existing [length and commitment proofs](OUTBOUND.md) do not verify exception routing in the listener or TCP delivery.

```sh
source env.sh
dotnet build tests/library/csharp -c Release
checks=tests/library/csharp/bin/Release/net11.0/Checks.dll
dotnet "$checks" producer-close
dotnet "$checks" metrics
python conformance/run.py --case stream.abort stream -- dotnet "$checks"
```
