"""Translate the two permitted clock postconditions, including guarded subtraction."""
import re


def translate(source):
    header = "#[total]\npub fn remaining(limit: u64, elapsed: u64) -> u64\n"
    if source.count(header) != 1:
        raise ValueError("Expected one total clock decision")
    clauses, brace, _ = source.split(header)[1].partition("\n{")
    if not brace:
        raise ValueError("Missing function body")
    terms = []
    for line in clauses.splitlines():
        match = re.fullmatch(
            r"    ensures \{ (limit ≤ elapsed|elapsed < limit) → result ≡ (0|limit|limit - elapsed) \}",
            line,
        )
        if not match:
            raise ValueError(line)
        guard, value = match.groups()
        if value == "limit - elapsed" and guard != "elapsed < limit":
            raise ValueError("Subtraction requires elapsed < limit")
        terms.append(f"({guard} → result = {value})")
    if not terms:
        raise ValueError("No postconditions")
    return "def clockSpec (limit elapsed result : Nat) : Prop :=\n  " + " ∧\n  ".join(terms) + "\n"
