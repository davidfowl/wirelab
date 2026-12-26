"""Recognize the reviewed Rattle output budget path in src/rattle/src/lib.rs.

This pins source text. It assumes the clock, transport and caller behave as
specified. It cannot check external modules, generated code or runtime timing.
"""
from hashlib import sha256

# The one controlled alternative from evidence/check-rattle-hints.py.
RESET = ("Some(budget) => Output { socket, budget },",
         "Some(_) => Output::new(socket, self.options.write_timeout),")

# Anchor each slice by a unique line prefix so edits elsewhere may shift it.
# Recheck the branches before renewing with sed -n '203,325p' ... | sha256sum.
_SLICES = (
    # 203–325: Output creation, write and flush checks, refusal, streaming writer.
    ("struct Output<'a> {", 123, "669eedff9f9614774fb03a6bab7607842c9724c0e44f8054847cd6682788ebf9"),
    # 404–421: Regular streams keep Output, owned/static bytes use write_parts.
    ("    fn send(self, mut output:", 18, "446b8a8e41ecc936f942115c671f1ff8765795804348c6655c07dab4f1e36278"),
    # 889–894: match the optional budget, including the no-hints case.
    ("    fn output<'a>(", 6, "113f927ee689e897eb854c0d9970044168f3d03a13e2cd8ff575c09db1eb1916"),
    # 1067–1172: Duplex is dispatched before hints. Keep the carry through
    # invalid duplex refusal, protocol selection and both final call sites.
    ("            let mut response = response;", 106, "70cef29df4ee48bd810e7939da7614908de6b64c46d7d524305b049f3d8dde9d"),
)


def reset(source: str) -> bool:
    """False for carry, True for the reset control. Reject other variants."""
    carry, restart = RESET
    if source.count(carry) + source.count(restart) != 1:
        raise ValueError("missing or ambiguous Rattle budget choice")
    changed = restart in source
    lines = source.replace(restart, carry).splitlines(keepends=True)
    end = 0
    for anchor, count, digest in _SLICES:
        starts = [i for i, line in enumerate(lines) if line.startswith(anchor)]
        if len(starts) != 1 or starts[0] < end:
            raise ValueError(f"missing, reordered or ambiguous Rattle source at {anchor.strip()}")
        end = starts[0] + count
        block = "".join(lines[starts[0]:end])
        if sha256(block.encode()).hexdigest() != digest:
            raise ValueError(f"unrecognized Rattle deadline change at {anchor.strip()}")
    return changed
