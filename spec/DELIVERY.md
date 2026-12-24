# When may a client publish a partial response?

Suppose the application asked for bytes 1 through 9. A server returns 206,
describes positions 1 through 2 of a three-byte representation and sends
`xy` in a chunk. The client can count two bytes well before it can confirm
the end of this message. [Page 28](../walkthrough.html) separates these events.

## Obligations and policy

[Go's TestBodyReadBadTrailer](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer_test.go#L19-L43)
reads two successful prefixes and gets an error on the next read. This is a
useful contract for a streaming reader. The application still has to decide
at what point it can treat a bounded interval as complete.

* [RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1)
  ends chunked framing with the last chunk, trailers and a final empty line.
  A count of decoded data does not establish this boundary.
* [RFC 9110 §15.3.7](https://www.rfc-editor.org/rfc/rfc9110#section-15.3.7)
  allows a subset and requires the client to inspect Content-Type and
  Content-Range. [§14.4](https://www.rfc-editor.org/rfc/rfc9110#section-14.4)
  prohibits recombining content under an invalid range.
* Our [range command](RANGES.md) supports a single interval, rejects
  multipart 206 responses and waits for successful framing and semantic
  checks before writing even the output line. This is a local choice.
  It costs up to 16 MiB of payload storage per active range client plus
  allocation overhead. The streaming download command has a different
  contract and can deliver a prefix before a later failure.

## A statement about every byte

For a closed request [a,b], a returned inclusive interval [f,l], decoded
length s and optional complete length n, the contract requires

1. s > 0 and f + s = l + 1.
2. For every i less than s, position f + i lies in [a,b] and is less than
   n whenever n is known.

[ByteRanges.delivered](../lean/ReturnedRange.lean) in the ByteRanges
namespace proves equivalence to a constant number of comparisons. Unknown
totals and larger totals share the same sentinel, 16,777,217, in the client
decision. All admitted offsets lie below it. The parser must still validate
every remaining digit after reaching the sentinel.

## Where the proof reaches the program

The [C# client](../src/csharp/RangeClient.cs) stages the body and parses
the field before calling PublishPartial. The synchronous method reads
[BodyBuffer.Length](../src/csharp/BodyBuffer.cs), calls Fits and either throws or calls Emit with the
same output, body, cancellation token and the two returned positions.
There is no await between measuring the body and this call.

The [inspector](../verification/inspect/Program.cs) checks signatures, resolved
call targets, locals, stack capacity and exception regions. The [exporter](../verification/delivery.py)
copies bytes and resolved tokens from the Release assembly. [DeliveryIL](../lean/DeliveryIL.lean)
recognizes two restricted instruction sequences. Their symbolic semantics
model the comparison, immediate, branch polarity and output argument slots.
An unsupported sequence fails the check. The model assumes a successful
length read on the staged body, bounded parsed positions and a canonical
Boolean. It trusts reflection, token resolution, this instruction model,
Lean's kernel and the runtime.

| Theorem | Result |
|---|---|
| arithmetic | Ordered endpoints make the signed subtraction and addition safe in the admitted domain |
| compiled | For normalized inputs, authorization of the correct 206 call is equivalent to the byte contract and a single part |
| failure | The complementary inputs reach refusal |
| fromSlice | Every satisfiable closed slice from the Lean origin model within the client's offset and payload limits is authorized |

The last theorem composes a reference slice with the compiled client check.
It assumes the normalized interval and length were supplied correctly.
The field reader, dispatch into PublishPartial, completion of the async pump,
Emit itself, successful I/O and payload authenticity remain outside these
theorems. [AnTT](../antt/src/Lib.antt) separately models one advertised slot
per octet, exact matching and withholding on pending trailers or failure.
The Blood and Rattle implementations have wire tests for this decision.
Native Rattle program verification remains open.

## Counterexamples checked two ways

The [control runner](../evidence/check-delivery.py) rebuilds isolated copies.
Each sends the same two bytes, xy, to the application. Lean must reject
the original proof on the changed bytes **and** accept a concrete witness
of the wrong authorization. A loopback replay checks the exact output.

| Deliberate change | Response interval | Correct output line | Changed output line |
|---|---|---|---|
| Count one extra byte | 1-1/3 | Withhold | 206 2 1-1 |
| Reverse the success branch | 1-3/4 | Withhold | 206 2 1-3 |
| Swap arguments to Emit | 1-2/3 | 206 2 1-2 | 206 2 2-1 |

Only the first change touches Fits. The last two explain why the caller
belongs in the proof. [Peer controls](../evidence/check-delivery-peers.py)
reproduce the length change in Blood and the Rust compatibility build.

The [wire suite](../tests/client/range_client_checks.py) pauses after xy, after the zero
chunk line and before the final LF. A 75 ms observation checks for premature
output or a closed pipe. It also ends the stream at every incomplete prefix
of the 34-byte chunked body and tests invalid trailers and a trailer-only
Content-Range. These observations sample schedules and cannot establish
a universal timing guarantee. [Recorded results](../evidence/delivery.log).

From the project root in the configured workspace, after building the direct
targets and inspector, run

```sh
source env.sh
python -m tests.client.range_client_checks
python evidence/check-delivery.py
python evidence/check-delivery-peers.py compat
bash evidence/check-antt.sh
```
