"""Rotate checked warm header workloads, alternating direction every five rounds."""
from ..uploads import alternate
from .inline import CASES
from .socket_run import ORDER

FORWARD = tuple(ORDER[i:] + ORDER[:i] for i in range(len(ORDER)))
ORDERS = (FORWARD + tuple(order[::-1] for order in FORWARD)) * 3


if __name__ == "__main__":
    alternate.main(CASES, ORDERS)
