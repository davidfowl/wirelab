"""Reuse the pinned scale case, changing only Store.dll location and order."""
from pathlib import Path
import sys
from unittest.mock import patch

from bench.scale.copy_path import run as scale

ORDER = ("stock", "local", "nginx") * 2


def capture(root, client, nginx, number):
    if number not in (1, 2) or not __debug__:
        raise ValueError("use 1 or 2 with assertions enabled")
    for name in (ORDER if number == 1 else ORDER[::-1]):
        arm = "stock" if name == "nginx" else name
        case = "on" if name == "nginx" else "csharp"
        print(number, name, file=sys.stderr, flush=True)
        with patch.object(scale, "HOST", root / arm / "Store.dll"), \
                patch.object(scale, "plan", return_value=[(number, case)]):
            scale.capture(client, nginx, False)


if __name__ == "__main__":
    folder, client, nginx = [Path(s).resolve() for s in sys.argv[1:4]]
    capture(folder, client, nginx, int(sys.argv[4]))
