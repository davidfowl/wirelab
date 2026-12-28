"""Build two private native task boards with the same pinned Rattle compiler."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[4]
PIN = "c4cd58e95999fa740bac07f7a85496121369bca1"
SHA = "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0"


def prepare(text):
    # Keep the same lock, ETag check and writer. Only the task content is shared.
    for old, new in (
        ("use std::sync::Mutex;", "use std::sync::{Arc, Mutex};"),
        ("    text: Vec<u8>,", "    text: Arc<Vec<u8>>,"),
        ("Response::new(200, task.text.clone())", "Response::shared(200, task.text.clone())"),
        ("Some(Task { text, tag })", "Some(Task { text: Arc::new(text), tag })"),
    ):
        if text.count(old) != 1:
            raise ValueError("check task board source")
        text = text.replace(old, new)
    return text


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compile_board(base, out, variant):
    board = base / "examples/apps_board.rs"
    cache = Path(os.environ["XDG_CACHE_HOME"]) / "bazel"
    subprocess.run(["bazel", f"--output_user_root={cache}", f"--output_base={out / 'bazel'}",
                    "--batch", "build", ":board_timing"], cwd=base, check=True)
    target = out / variant
    shutil.copy(base / "bazel-bin/board_timing", target)
    print(variant, digest(board), digest(target), flush=True)


def build(out):
    tools = ROOT.parent / ".tools"
    compiler = tools / "rattle/rattle/build/rattle"
    if digest(compiler) != SHA:
        raise ValueError("check scripts/setup-rattle.sh and the pinned compiler")
    out.mkdir(parents=True, exist_ok=True)
    (out / ".tools").symlink_to(tools, target_is_directory=True)
    tree = out / "tree"
    tree.mkdir()
    data = subprocess.check_output(["git", "archive", PIN, "src/rattle"], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=data, check=True)
    base = tree / "src/rattle"
    board = base / "examples/apps_board.rs"
    with (base / "BUILD.bazel").open("a") as file:
        file.write("""
rattle_binary(
    name = "board_timing",
    proved = False,
    o3 = True,
    root = "examples/apps.rs",
    srcs = ["examples/apps.rs", "examples/apps_board.rs", "examples/apps_jobs.rs"],
    deps = ["@rattle//library/std", ":http11"],
)
""")
    for variant in ("stock", "prepared"):
        if variant == "prepared":
            board.write_text(prepare(board.read_text()))
        compile_board(base, out, variant)
    if digest(out / "stock") == digest(out / "prepared"):
        raise ValueError("identical native builds")


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
