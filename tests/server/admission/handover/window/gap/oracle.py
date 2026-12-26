"""Evaluate all three policies over one sequence of sampled clocks."""
from pathlib import Path

from ..attribution.trace import decisions


def thresholds(triples):
    return decisions([(0, *triple) for triple in triples], program=Path(__file__).with_name("Gap.lean"))
