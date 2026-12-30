"""Tell a leak from the ordinary ups and downs of a server's memory at rest."""
from statistics import fmean

GROWTH = 1.10


def grew(quiet):
    """Whether the average of the later half is over the limit. A leak lifts every reading.

    The highest reading of each half says less: one jump decides it."""
    half = len(quiet) // 2
    return fmean(quiet[half:]) > fmean(quiet[:half]) * GROWTH
