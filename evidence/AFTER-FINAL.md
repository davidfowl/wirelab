# Who can move after the final response?

A proxy can finish writing a body without knowing how far the origin
has read. The [previous model](INTERIM.md) froze both peers at the
response. This experiment lets them continue. The key change is to
separate two permissions.

1. The sender can put the next request on the same stream after writing
   the current body and receiving a complete response, if neither peer
   requested close. This experiment deliberately uses a serial client.
2. The origin must wait to parse that request until it has consumed the
   previous body. It can instead close. An incomplete body does not turn
   into the start of a new request because the server sent a final.

[RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3)
requires the server to read the entire request body or close after its
response. The client must consume the entire response before reuse.
[Section 9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
also permits pipelining subject to ordering and retry constraints.
[Section 9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
addresses simultaneous reads and writes. This model makes a local
choice to finish an outstanding fixed-length body on a persistent
connection. It does not specify a universal response to 417, replay
a rejected operation, or allow retries of a non-idempotent request.

## Two experiments with different response boundaries

| Event | Request sender | Origin |
|---|---|---|
| Complete empty final in place of 100, persistent | Finish the outstanding body, then queue GET | Drain the declared bytes before parsing GET |
| Complete empty final with close | Omit the body and stop | Close without parsing another request |
| Streaming 200 head after permission to send | Continue the body even if the connection will close | Complete the echo only after reading the body |

The empty response case follows the [Go transport tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport_test.go#L1228-L1250).
The [comparison client](../comparison/after_final.go) uses the installed Go 1.27.5
library, separately from the cloned source used for study. The loopback peer
sends 200, 417 or 500 with a zero-length body, with and without close.
It checks for exactly three content bytes and a GET on the original
socket, or immediate EOF. The three direct upload commands use their
own one-shot policy, covered by [different tests](pool-wire.log).
Go is only a comparison dependency.

For the streaming branch, [the peer](../tests/models/after_final_checks.py) sends the
head and waits for the 200 head before writing content. It waits for
the echo of zero, one, two or three individual bytes before sending the
remaining body. In the persistent case the next GET is appended to
that last write. All three direct servers returned the exact echo,
response terminator and expected successor or EOF. Each ran sixteen
exchanges covering both close settings and both Expect settings.
The harness replays the model's terminal projections. It cannot force TCP
packetization, observe native buffer counts, or establish a proxy trace.

## Which progress claims survived?

[AfterFinal.tla](../tla/AfterFinal.tla) has a three-unit body and
one unit of buffering on each hop. Its three counters represent bytes
sent, forwarded and consumed. The relay preserves order. We start
after a final response head. A closing empty final may suppress a body.
The streaming response still owes its terminator. Complete successful
requests and connected peers are assumed. Timeouts, cancellation,
compression, corruption, proxy transformation and truncated uploads
are separate questions. Weak fairness of work excludes infinite idle
stuttering. Every work action makes irreversible progress.

The baseline exhausted 52 states. A successor could already be queued
with one, two or three bytes consumed. Six changes failed independently.

| Change | Result |
|---|---|
| Suppress the body while promising persistence | Deadlock with zero bytes sent |
| Make drain wait for a queued successor | Deadlock with two sent, one forwarded and none read |
| Queue before writing the body | Written fails |
| Treat a streaming head as a complete response | StreamEnd fails |
| Parse immediately on queuing | Consumed fails with only one byte read |
| Ignore close | Persistence fails |

[Lean](../lean/AfterFinal.lean) models only the three byte movements.
For any positive window and any body length n, the sum of remaining
bytes at the three stages decreases by one per movement. If the
receiver has not finished, at least one movement is possible.
Every finite path starting empty has at most 3n byte moves and every
maximal one ends at exactly 3n. These results exclude an infinite
sequence of byte moves but cannot force a scheduler to run them.
The suffix theorem applies [FixedDrain](../lean/FixedDrain.lean) to
an arbitrary consumed prefix and arbitrary packet segmentation,
assuming an ordered byte stream and the correct declared length.

The [graph reader](../tla/after_final_bridge.py) projects the byte counts
from each TLC state. It asks Lean to compare the **entire set of available
byte moves** for each open streaming state and each open persistent
empty-final state after receipt. Control events leave these counts
unchanged. The other states must have no byte moves. Lean checked
52 ordered triples, 45 move sets and 42 projected byte edges.

A deliberate omission at (2,1,0) leaves no moves. A theorem that every
remaining move is legal still passes. Equality with the model fails.
The matching TLC change produces a deadlock. The DOT reader, state
selection, mapping to byte events and correspondence with executable
socket code are outside the proof. No Rattle proof covers the whole
scheduling rule or the historical Go incident.

## Reproduce

From the project root with native targets built and the pinned TLC
jar available, run

```sh
source env.sh
RATTLE_EXE=src/rattle/bazel-bin/wire python -u tla/check-after-final.py --replay
python evidence/case_index.py --check
```

Omit `--replay` for just TLC, the graph comparison and Lean.
[Model run under TLC 1.7.4](after-final-tlc.log) · [Its source hashes](after-final-tlc.inputs) ·
[Earlier run with the server and Go replays](after-final.log) · [Its source hashes](after-final.inputs) ·
[Walkthrough page 52](../walkthrough.html) · [CVE ledger](CASES.md)
