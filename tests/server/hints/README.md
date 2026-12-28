# Does the interim response guard read the field the handler set?

[The handler](../../../src/blood/early_hints.blood) sets status 103 and
then sets `Response.hints`. The send loop tests that flag before applying
the version, count and field checks. [RFC 8297 §2](https://www.rfc-editor.org/rfc/rfc8297#section-2)
describes 103 Early Hints. The count limit and skipping 103 on HTTP/1.0
are local policy.

At [90329ad4](https://github.com/davidfowl/wirelab/commit/90329ad4)
the native host passed its socket checks, but the [IR extractor](ir.py)
failed before Lean ran. Its template expected the flag at byte 130.
In the 48-shard Blood 0.0.19 export the setter wrote status 103 at
byte 224 and true at byte 226. The loop loaded byte 226.

The checker pins byte 226 in both places and checks every exported
definition. Moving either access back to byte 130 must fail. The
refusal pointer, count, field and version controls remain in place.
If the layout changes again, inspect the setter and the reader together.

From the repository root with the pinned tools on PATH, run

```sh
python -B -m unittest tests.server.hints.test_ir
python -u -m tests.server.hints.ir
(cd tests/server/hints/blood && blood build -o hints)
python tools/netns.py python -u -m tests.server.hints.run tests/server/hints/blood/hints
```

[Lean](../../../lean/BloodEarlyHints.lean) checks the extracted decision
and legacy counts. The structural comparison assumes the compiler's
symbol mapping and manifest. It covers the selected blocks before
optimization. It cannot establish that the executable implements every
IR instruction or that a client received a hint.

Reviewer `memory_direction` independently checked eaa9997f. Moving the
field only in the secondary setter failed even though the primary
definition and the shard lengths were unchanged. A synthetic write
clearing the flag after the checked prefix still passed extraction.
The proof assumes the flag survives until the caller reads it.
