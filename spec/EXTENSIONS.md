# When does a chunk extension end?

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
matrix for [C#](../direct/csharp/ExtensionTable.g.cs),
[Blood](../direct/blood/extension_table.blood) and
[Rattle](../rattle/src/extension_table.rs). State 9 rejects permanently.
Column 8 tests whether the scanner can finish. Column 9 is reserved.
The [CIL proof](../lean/ChunkExtIL.lean) interprets both compiled lookups
and checks the fold, terminal test and early rejection for all octet lists.
It assumes the caller starts at state 0, supplies the exact extension
bytes after the hexadecimal prefix and checks column 8. The [caller check](../lean/ChunkCaller.lean) then matches the entire
Release method against one CIL template with resolved method tokens.
It extracts the terminal constant, verifies the initial state, and proves
that throwing on the first dead state gives the same acceptance as the
full fold. This is a specialized interpretation of that instruction
sequence. It trusts the template semantics, reflection, character access
and the correspondence between the suffix and the remaining string
after Count succeeds. It leaves hexadecimal scanning, size conversion,
JIT execution and Blood and Rattle machine code outside the proof.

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
The explicit compatibility argument to the control builds a changed
Rust executable. Omit it for the C# and Blood controls alone.

```sh
source env.sh
python tools/generate_ext.py
python -m tests.framing.extension_checks
python evidence/check-ext.py compat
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
changed cell. Only the changed builds accept the unfinished value.
AnTT evenSlashes, oddSlashes and escapeSplit check the quoted subgrammar
as events. A changed escape transition breaks oddSlashes. These
experiments do not establish native verification of the full reader.

The [caller control](../evidence/check-chunk-caller.py) leaves both lookup
exports byte-identical and changes only the end column from 8 to 1.
Lean [detects the change](../evidence/chunk-caller.log) and proves the
resulting rejection of a valid empty suffix. A table-only check would
have missed it.
