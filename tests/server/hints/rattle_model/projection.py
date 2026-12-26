"""Textual projection of the reviewed Rattle hint loop, not a compiler check."""

from hashlib import sha256

_START = "\n            let mut hinted = None;\n"
_END = "                hinted = Some(output.budget);\n            }\n"
# sed -n '910,950p' src/rattle/src/lib.rs | sha256sum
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


def project(source: str) -> dict[str, bool]:
    """Identify exact alternatives and pin all other text inside the loop."""
    if source.count(_START) != 1 or source.count(_END) != 1:
        raise ValueError("missing or ambiguous hint loop boundary")
    start = source.index(_START) + 1
    end = source.index(_END) + len(_END)
    loop = source[start:end]
    flags = {}
    for name, (old, new) in MUTATIONS.items():
        if source.count(old) + source.count(new) != 1:
            raise ValueError(f"missing or ambiguous hint decision: {name}")
        flags[name] = old in source
        if (old if flags[name] else new) not in loop:
            raise ValueError(f"decision outside hint loop: {name}")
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
    "grant": "if h.expect && (h.mode == policy::Mode::Chunks || h.size > 0) {",
}


def check_premises(source: str) -> None:
    lines = source.splitlines()
    for name, fragment in PREMISES.items():
        if sum(line.strip() == fragment for line in lines) != 1:
            raise ValueError(f"review hint premise: {name}")
