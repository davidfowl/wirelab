"""Textual projection of the reviewed Rattle hint loop, not a compiler check."""

from hashlib import sha256

_START = "\n            let mut hinted = None;\n"
_END = "                hinted = Some(output.budget);\n            }\n"
# At 83a89442: sed -n '1282,1322p' src/rattle/src/lib.rs | sha256sum
_BASELINE = "10380910f085b418ed22dbccec3ad7419847db2fbdc52bb581f177ce69031989"

MUTATIONS: dict[str, tuple[str, str]] = {
    "chargeGrant": (
        "self.options.max_interim - granted as usize;",
        "self.options.max_interim - 0 * granted as usize;",
    ),
    "spend": ("left -= 1;", "left -= 0;"),
    "suppress": ("if !h.legacy {", "if true || !h.legacy {"),
    "flush": (
        "if output.write_all(&section).and_then(|_| output.flush()).is_err() {",
        "if output.write_all(&section).is_err() {",
    ),
    "cancel": (
        "response = next();\n                    if worker.is_some_and(|slot| slot.cancelled())",
        "response = next();\n                    if false && worker.is_some_and(|slot| slot.cancelled())",
    ),
    "expiry": (
        "if output.budget.remaining() == 0 {",
        "if false && output.budget.remaining() == 0 {",
    ),
}


def loop_bounds(source: str) -> tuple[int, int]:
    if source.count(_START) != 1 or source.count(_END) != 1:
        raise ValueError("missing or ambiguous hint loop boundary")
    start = source.index(_START) + 1
    end = source.index(_END) + len(_END)
    if start >= end:
        raise ValueError("reversed hint loop boundaries")
    return start, end


def mutate_loop(source: str, old: str, new: str) -> str:
    start, end = loop_bounds(source)
    loop = source[start:end]
    if loop.count(old) != 1:
        raise ValueError(f"missing or ambiguous mutation: {old}")
    return source[:start] + loop.replace(old, new) + source[end:]


def project(source: str) -> dict[str, bool]:
    """Identify exact alternatives and pin all other text inside the loop."""
    start, end = loop_bounds(source)
    loop = source[start:end]
    flags = {}
    for name, (old, new) in MUTATIONS.items():
        if loop.count(old) + loop.count(new) != 1:
            raise ValueError(f"missing or ambiguous hint decision: {name}")
        flags[name] = old in loop
        loop = loop.replace(new, old)
    if sha256(loop.encode()).hexdigest() != _BASELINE:
        raise ValueError("unrecognized change to hint loop")
    return flags


# Outside the loop. These are reviewed source anchors for the premises
# of the arithmetic proof, not part of the six projected decisions.
PREMISES = {
    "maximum": "const MAX_INTERIM: usize = 16;",
    "positive": "|| !(1..=MAX_INTERIM).contains(&self.max_interim)",
    "constructor": "options.validate()?;",
}


def check_premises(source: str) -> None:
    lines = source.splitlines()
    for name, fragment in PREMISES.items():
        if sum(line.strip() == fragment for line in lines) != 1:
            raise ValueError(f"review hint premise: {name}")


# The 100 guard is outside the 103 loop. Require the reviewed write
# immediately under it, so an unrelated condition cannot stand in for it.
# With continue_on_read the body's reader writes it instead, once at most, so
# counting it here is still right.
GRANT = r"""            let expects = upload.is_none() && h.expect && (h.mode == policy::Mode::Chunks || h.size > 0);
            let later = expects && !buffer && self.options.continue_on_read;
            if expects && !later {
                // RFC 9110 §10.1.1. The peer may be waiting for the grant
                // before sending a body. See spec/HANDOFF.md and #66.
                let mut grant = Output::new(reader.get_mut(), self.options.write_timeout);
                if grant.write_all(b"HTTP/1.1 100 Continue\r\n\r\n").and_then(|_| grant.flush()).is_err() {"""
REPEAT = GRANT.replace("upload.is_none() && ", "")


def first_visit_only(source: str) -> bool:
    start, _ = loop_bounds(source)
    before = source[:start]
    if before.count(GRANT) + before.count(REPEAT) != 1:
        raise ValueError("missing or ambiguous Continue guard")
    return GRANT in before
