# When does a chunk extension end?

**Servers no longer accept them.** Since December 2026 all three servers refuse every chunk extension in a request ([framing rules](FRAMING.md#what-about-values-that-almost-parse)). The grammar and proofs below still govern our clients, which read extensions in a response, and the shared size-line parser.

[RFC 9112 §7.1.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1.1)
allows extensions on every chunk, including the last one. Ignore
unrecognized extensions after parsing their syntax. The direct readers
apply strict syntax and a separate line and overhead budget. A malformed
request that has not yet committed a response gets 400 and close. A
client cannot reuse the connection on an invalid response.

The [Kestrel tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/ChunkedRequestTests.cs#L23-L33)
exercise missing names, embedded line endings and separators. The
[positive cases](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/ChunkedRequestTests.cs#L61-L72)
include escaped quotes, empty values and mixed presence of values.
We generalized these examples to both zero and data chunks.

## Independent specification

```abnf
chunk-ext = *( BWS ";" BWS token [ BWS "=" BWS ( token / quoted-string ) ] )
```

The [token](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.2)
and [quoted-string](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.4)
rules differ. Token values cannot be empty. Quoted strings can. A
semicolon inside quotes is data. A backslash consumes one permissible
octet, even if that octet is a quote or another backslash. BWS is
permitted before an actual delimiter. Trailing whitespace with no
following delimiter fails this grammar. Senders should generate no BWS.

[ChunkExt.lean](../lean/ChunkExt.lean) defines a language by concatenation,
alternation and repetition. Concatenation considers every possible split.
A second definition gives the ten-state scanner. For every state the
proof identifies the language of acceptable continuations. Reading
one symbol takes that language to its derivative, the words that could
legally follow that symbol. Induction gives equivalence in both directions
and independence of read partitioning. A shared octet classification
maps bytes into eight classes. The [independent byte regex](../tests/framing/extension_checks.py)
checks the classification on live messages.

[Generation](../tools/generate_ext.py) emits 256 class entries and a 100-cell
matrix for [C#](../src/csharp/ExtensionTable.g.cs),
[Blood](../src/blood/extension_table.blood) and
[Rattle](../src/rattle/src/extension_table.rs). State 9 rejects permanently.
Column 8 tests whether the scanner can finish. Column 9 is reserved.
The [CIL proof](../lean/ChunkExtIL.lean) interprets both compiled lookups
and checks the fold, terminal test and early rejection for all octet lists.
The caller must still supply the right suffix, start in state 0 and check
column 8 when no bytes remain.

## Where does the size stop?

Take the bytes `000aF;v="a;b"` after removing CRLF. The five hexadecimal
digits give 175. The scanner starts at the semicolon at offset 5. If a size
reader returned 175 but said it consumed six bytes, the scanner would see
`v="a;b"` and reject a valid line. Checking the numeric result alone misses
that error. The same split matters on a last chunk such as `00;v=x`.

[ChunkPrefix.spec](../lean/ChunkPrefix.lean) asks whether **any** split gives
a nonempty hexadecimal numeral of the right value followed by a legal
extension. The implementation takes the **longest** hexadecimal prefix.
Why are those equivalent? A hex digit is a token character. At an extension
boundary the grammar can end or start with whitespace or a semicolon.
It cannot start with a token character. The proof uses that fact to show
that a successful split consumes exactly the digits the scanner skips.

| Line without CRLF | Decision before body accounting |
|---|---|
| `;v=x` | Reject the missing first digit. |
| `4000000000000` | Accept exactly 1 PiB at the local per-chunk cap. |
| `4000000000001` | Reject a representable size above the cap. |
| `10000000000000000` | Reject an unsigned 64-bit overflow. |
| `aF;v=` | The size fits. Reject the missing extension value. |

The cap and the 8 KiB line budget are local policy. RFC 9112 §7.1
requires a hexadecimal size and calls out overflow. The server also
enforces cumulative payload and overhead limits outside this method.
Those hold every request to 16 MiB, so only a client whose caller raised
its limit accepts a larger chunk.

## What connects this to the compiled parser?

The [inspector](../verification/inspect/Program.cs) resolves the specific
`ReadOnlySpan<byte>` indexer and unsigned `Utf8Parser.TryParse` overload,
then [compares](../verification/ext_path.py) the .NET 11 test executable
and public library. It allows metadata token numbers to differ after
resolving their identities. It compares the 135-byte method, local types,
both lookup methods and all 356 cells.

[ChunkCaller.exactChunk](../lean/ChunkCaller.lean) checks a specialized
interpretation of the observed instruction sequence against the split
requirement, for every byte list and returned size. The layout includes
the first-digit guard, format `X`, unsigned cap, byte loads, early throw
on state 9 and final column. [The prefix theorem](../lean/ChunkPrefix.lean)
assumes that for an input starting with hex, the runtime returns the exact
unsigned 64-bit value and maximal consumed length, or reports overflow.
The theorem also relies on the model of the instruction sequence,
reflection, span access and the digit predicate. It does not verify the
BCL, JIT, transport, or the machine code of Blood or Rattle.

The [runtime probe](../verification/chunk/Parser.cs) separately compares the
.NET primitives with an independent calculation. It checks all 256 initial
byte classifications, changes the next byte after selected prefixes and
tests leading zeroes through 8 KiB. Those finite observations can refute
the assumption. They cannot establish it for every input.

[ExtendedBody](../lean/ExtendedBody.lean) proves that a nonempty valid
extension cannot start with another hexadecimal digit or contain CR.
Consequently the reader can stop accumulating digits and skip the
extension without changing size. Every serialized sequence of nonempty
binary chunks with valid extensions, a separately extended zero chunk
and admissible trailer pairs returns the original concatenated payload,
ordered pairs and untouched suffix. Losing the last LF cannot yield
success. This is a batch theorem over unbounded naturals. The
[incremental body proof](STREAMING.md#every-cut) still excludes
extensions and populated trailer fields. A single combined streaming
refinement and live limit proofs remain open.

## Reproduction

From the project root after building the direct readers, run the following.
The control builds its Rattle clients with rustc, not natively.

```sh
source env.sh
bash verification/prove.sh
python evidence/check-chunk-caller.py
python tools/generate_ext.py
python -m tests.framing.extension_checks
python evidence/check-ext.py
bash evidence/check-trailer-pairs.sh --live
bash evidence/check-antt.sh
```

[Focused results](../evidence/extensions.log) use .NET 11, Blood and
rustc compatibility. Each server ran 1,226 positive and 886 negative
cases including all 256 octets at four positions in both chunk roles.
It also ran 134 two-write schedules. Each client ran 66 cases. The
[77-byte fixture](../lean/EmitExtendedBody.lean) adds all 78 cuts per
server and three write widths per client, with a following exchange.

The [changed readers](../evidence/check-ext.py) allow end of line while
still inside quotes. The proof rejects the new C# matrix and checks the
changed cell. Only the changed clients accept the unfinished value, in
all three languages. The servers refuse every extension, so they cannot
show the difference.
AnTT evenSlashes, oddSlashes and escapeSplit check the quoted subgrammar
as events. A changed escape transition breaks oddSlashes. These
experiments do not establish native verification of the full reader.

The [compiled controls](../evidence/check-chunk-caller.py) distinguish
three mistakes. Changing the end column from 8 to 1 leaves both tables
untouched but rejects even the empty suffix. Changing the row stride
from 10 to 9 leaves the caller and cells alone but changes the lookup.
The [proof script](../verification/prove.sh) also recompiles with decimal
format `D`. The suffix theorem still passes. The format check and
whole-line theorem must fail. This is why the prefix belongs in the
specification even though the extension table never sees a digit of it.
