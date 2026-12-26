# Decimal framing and the cost of normalization

[Go's length tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer_test.go#L287-L318)
separate decimal syntax from numeric range.
[Kestrel's read test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/MessageBodyTests.cs#L26-L52)
returns exactly five bytes and then zero. The general question is whether
any allowed length, split into any number of reads, leaves the next
message untouched.

## Which requirements come from HTTP?

[RFC 9110 §8.6](https://www.rfc-editor.org/rfc/rfc9110#section-8.6) specifies
one or more decimal digits and requires protection against conversion
overflow. Recipients can reject duplicate lengths or replace equal values
with one. [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3)
orders framing decisions. The fixed-length case below assumes no transfer
coding and a message eligible for a body. A premature EOF is incomplete.
The 16 MiB request allowance is a local resource choice. Blood previously
used its 1 MiB default. The three local listeners now share this fixed-body
limit. Empty list members are rejected by the decimal model.

## What the build proves

1. [Decimal.appendExact](../lean/Decimal.lean) interprets the extracted
   CIL of [DecimalLength.Append](../comparison/kestrel/DecimalLength.cs). For every
   accumulator up to 16 MiB and every digit 0 through 9, checked unsigned
   multiplication and addition return the exact mathematical result.
   A mutated multiplier of nine breaks this theorem.
2. The Lean driver stops arithmetic on oversized values, while checking
   every remaining character. [Decimal.exactDecimal](../lean/Positional.lean)
   proves equivalence to an independent sum of powers of ten. Leading
   zeroes preserve every nonempty numeral. Decimal.countBytes covers
   arbitrary partitions of a numeral, including empty reads.
3. Decimal.agree and disagreement cover lists of trimmed members. The
   [AnTT comparison model](../antt/src/Lib.antt) starts after comparison
   with the first value. A disagreement survives every prefix and suffix.
   Its negative control permits unequal values and must fail.
4. Decimal.boundary and incomplete prove exact splitting of a byte list
   and rejection of truncation. They describe a complete input buffer.
   Transport scheduling and live stream consumption remain unproved.

5. [Digit.isDigit](../lean/Digit.lean) interprets the release CIL of
   [LengthEncoding.IsDigit](../comparison/kestrel/LengthEncoding.cs) with wrapping
   32-bit subtraction and an unsigned comparison. It checks every
   byte against the independent range 48 through 57. Digit.noSign rejects
   either sign with any suffix. Digit.transparent proves that adding the
   modeled decoder before the bounded decimal parser preserves its result
   for all byte lists. Even an arbitrarily long prefix of zeroes cannot
   turn an in-budget number into a value too wide for the decoder.

The two CIL links cover digit classification and arithmetic. Field extraction,
the caller's loop and range guards, the limit configuration, the runtime
and the adapters' control flow remain outside that link. The dialect
parser in the original comparison used normalized decimal slices. The Blood
package owns its [decimal reader](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/pkg/http/http.blood#L489-L503).
Neither executable has an end-to-end length proof.

## Native Blood request length

The [Blood comparison](../bench/representations/length/bounded/) reads a
single decimal directly from the trimmed field. Its [loop check](../bench/representations/length/bounded/loop.py)
matches the instructions and register operands of one optimized x86-64
consumer and extracts the digit and accumulator constants. Given one
loaded byte and an accumulator in range, [Lean](../bench/representations/length/bounded/Loop.lean)
checks the modeled update against `Decimal.step` and the bound even on
the path where the CPU computes and discards a candidate. The check
trusts the disassembler and the instruction model. It excludes the
caller, branch destinations outside the loop, memory access and the
final HTTP status. The server tests exercise those paths separately.

## Measured local behavior

This table records an earlier adapter comparison. It has no revision label.
The current libraries follow the strict repeat policies in [#104](https://github.com/davidfowl/wirelab/issues/104)
and [#186](https://github.com/davidfowl/wirelab/issues/186). For the current
libraries see the [framing rules](../spec/FRAMING.md#step-2--classify-the-fields)
and the [request](../tests/library/framing_edges.py) and
[response](../tests/library/client_framing.py) checks.

| Input | Kestrel adapter | Blood | Dialect via rustc |
|---|---|---|---|
| Exactly 16 MiB then another request | Echo and next response | Echo and next response | Echo and next response |
| Limit plus one declared | 413 | 413 | 413 |
| Equal fields on separate lines | 400 | 200 | 200 |
| Equal comma list | 400 | 400 | 200 |
| Conflicting lengths | 400 and close | 400 and close | 400 and close |
| Leading plus | 400 and close | 400 | 400 |
| Decimal 2⁶⁴ | 400 | 400 | 413 |

## What changed in Kestrel

In the [historical .NET 8.0.34 comparison](length-demo-net8.log), our local
adapter accepted a leading plus before registration of a field-specific
decoder and rejected it afterwards. Ordinary middleware was too late to
distinguish the original sign. The [8.0.34 source](https://github.com/dotnet/aspnetcore/blob/v8.0.34/src/Servers/Kestrel/Core/src/Internal/Http/HttpRequestHeaders.cs#L95-L134)
explains the conversion path.

Both projects now target **.NET 11**. The shipped [11.0.1 parser](https://github.com/dotnet/aspnetcore/blob/v11.0.1/src/Servers/Kestrel/Core/src/Internal/Http/HttpRequestHeaders.cs#L94-L142)
checks the first octet on its default path and uses NumberStyles.None
after custom decoding. The [current upstream tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpRequestHeadersTests.cs#L713-L733)
also reject signed values with a custom encoding. The [new local comparison](length-demo.log)
returns 400 in both builds. This means the .NET 11 result alone cannot
tell us whether our decoder ran.

We retain RequestHeaderEncodingSelector only for Content-Length so the
application's digit decision has an explicit CIL proof. Kestrel has
already separated the field and trimmed optional whitespace. The hook
drops redundant leading zeroes and supplies a nonnumeric replacement
for a malformed or over-wide value. The framework owns conversion and
error handling. The decoder allows at most 19 significant digits.
Kestrel still rejects values outside Int64 even with 19 digits.

[Decoder tests](../comparison/kestrel/LengthEncodingChecks.cs) cover all 256 interior
octets and nine edge cases. [Socket tests](../tests/framing/length_checks.py) check signed
values, an exact 16 MiB body and two pipelines where header-like data in
the body must survive unchanged but a signed length in the next request
must cause 400 and close. See the [new local run](decimal-strict.log).

Run `./verify.sh compat` or, after building, `source env.sh` and
`Logging__LogLevel__Default=Warning python -m tests.framing.length_checks`. Both verification
modes now require the signed-length checks. This is a local conformance
experiment. No claim about exploitability or deployed servers follows.

## Reproduce the counterexample

In the provisioned workspace run `source env.sh` followed by
`python evidence/length-demo.py` from the project root with port 18090 free.
[The experiment](length-demo.py) builds two temporary copies of the local
project in sequence. For this pair the only source change is registration of the decoder.
Both must echo a normal three-byte request and preserve the next response.
The demo also requires the extracted IsDigit and Append instruction bytes
to be identical between builds. The [recording](length-demo.log) must show two 400 responses under .NET 11. Review this baseline on upgrade.

The demo then builds a third disposable variant that changes the decoder
loop to reject the otherwise valid digit 3. Length 2 still returns 200.
Length 3 returns 400. This checks that the runtime uses the hook on that
request. It does not establish universal invocation or prove that every
framework parser path reaches the same code.
