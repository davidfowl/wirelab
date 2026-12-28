"""Build separate native task board capacity probes after build.py."""
from pathlib import Path
import subprocess
import sys

import build


def instrument(text):
    for anchor, probe in (
        ("task.text.clone());", 'eprintln!("body {} {} {}", task.text.len(), task.text.capacity(), response.body.capacity());'),
        ("let response = tagged(empty(status), &tag);", 'eprintln!("store {} {} {}", text.len(), text.capacity(), std::mem::size_of::<Task>());'),
    ):
        if text.count(anchor) != 1:
            raise ValueError("check task board source")
        text = text.replace(anchor, anchor + "\n        " + probe)
    return text


if __name__ == "__main__":
    out = Path(sys.argv[1]).resolve()
    base = out / "tree/src/rattle"
    stock = subprocess.check_output(
        ["git", "show", build.PIN + ":src/rattle/examples/apps_board.rs"],
        cwd=build.ROOT, text=True)
    for variant, source in (("stock-probe", stock), ("prepared-probe", build.prepare(stock))):
        (base / "examples/apps_board.rs").write_text(instrument(source))
        build.compile_board(base, out, variant)
