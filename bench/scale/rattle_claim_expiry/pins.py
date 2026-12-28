"""Only the post-#367 stores and the already pinned external tools."""
from hashlib import sha256

from bench.scale.rattle_watches.trial import PINS as OLD, require

PINS = {
    "control": "e1b1d2e08fd45c00fc85490493dd2bb1d36ba4cfa44a5c0b85d606bdee71b006",
    "guard": "765e9b3a41d62b3023c69eec52f314db4418e3adbdb1a025bdab27d3fe081013",
    "stock": "cadb5d4bdc0eaef1cc051d1a7bb2efb14ffd32d756918cfd44e4ce571de9c4c4",
    "active": OLD["active"],
    "Hyper": OLD["Hyper"],
}


def verify(bins):
    for name, path in bins.items():
        data = path.read_bytes()
        require(sha256(data).hexdigest() == PINS[name], "binary")
        if name not in ("active", "Hyper"):
            require(data == path.with_suffix(".verdict").read_bytes(), "native publication")
