"""Run the pinned Blood vector selection with a recording sink and compare to Lean."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .build import PIN, ROOT

PROGRAM = r'''namespace vectors

priv fn record(a: [u8], b: [u8]) -> u64 needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_out(a)?
    std.sys.Stdio.write_out(b)?
    std.sys.Stdio.write_out("\n")?
    a.len + b.len
}

priv fn sample(first: [u8], body: [u8], tail: [u8], sent: u64, altered: bool) needs { std.sys.Stdio } {
    if altered {
        CHANGED
        assert result is .Ok(n) && n > 0
    } else {
        ORIGINAL
        assert result is .Ok(n) && n > 0
    }
}

pub fn main() -> u8 {
    provide { std.sys.Host } {
        let head: [u8] = b"abcd"
        let body: [u8] = b"efgh"
        let tail: [u8] = b"ijkl"
        for altered in [false, true] {
            for i in 0..5 {
                for j in 0..5 {
                    for k in 0..5 {
                        for n in 0..(i+j+k) {
                            sample(head[0..i], body[0..j], tail[0..k], n, altered)
                        }
                    }
                }
            }
        }
        0
    }
}
'''


def source():
    code = subprocess.check_output(["git", "show", f"{PIN}:src/blood/idle.blood"], cwd=ROOT, text=True)
    begin = code.index("let result = if sent < first.len")
    select = code[begin:code.index("\n        match result", begin)]
    call = "std.sys.Net.send_vectored2(peer, "
    if select.count(call) != 3 or select.count("tail[sent-first.len-body.len..") != 1:
        raise ValueError("unexpected vector selection")
    select = select.replace(call, "record(")
    changed = select.replace("tail[sent-first.len-body.len..", "tail[0..")
    return PROGRAM.replace("ORIGINAL", select).replace("CHANGED", changed)


if __name__ == "__main__":
    lean = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                    Path(__file__).with_name("Cursor.lean")]).splitlines()
    with TemporaryDirectory() as tmp:
        tree = Path(tmp)
        (tree / "package.blood").write_text('Package { name: "vectors", entry: "vectors.main" }\n')
        (tree / "main.blood").write_text(source())
        subprocess.run(["blood", "build", "-o", "vectors"], cwd=tree, check=True)
        native = subprocess.check_output([tree / "vectors"]).splitlines()
    count = len(lean)
    if count != 750 or len(native) != 2 * count or native[:count] != lean:
        raise ValueError("unexpected ordinary run")
    # 5 head lengths × 5 body lengths × (0 + 0 + 1 + 2 + 3) nonzero tail offsets.
    changed = sum(a != b for a, b in zip(native[count:], lean, strict=True))
    if changed != 150:
        raise ValueError(f"unexpected differences: {changed}")
    print(count, "matched offers and", changed, "tail rewinds detected")
