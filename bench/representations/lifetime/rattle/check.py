"""Check both disposable rustc builds. Pass --measure for the separate allocation probe."""
import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from build import CASES, HERE, compile_rust, prepare


def check(root, src):
    for path in ("checks/representations.rs", "checks/representations.sh", "examples/hello.rs", "compat_tests.rs"):
        (src / path).parent.mkdir(exist_ok=True)
        shutil.copyfile(root / "src/rattle" / path, src / path)
    subprocess.run(["git", "apply", HERE.parents[1] / "storage/rattle/checks.patch"], cwd=src.parents[1], check=True)
    compile_rust(src, "--test", "compat_tests.rs", "-o", "checks/compat")
    subprocess.run(["checks/compat"], cwd=src, check=True)
    subprocess.run(["bash", "checks/representations.sh"], cwd=src, check=True)


def measure(src, variant):
    def edit(name, marker, replacement):
        path = src / "src" / name
        text = path.read_text()
        assert text.count(marker) == 1, marker
        path.write_text(text.replace(marker, replacement))

    # The probe reads the cursor's actual capacity immediately after collection.
    edit("request_body.rs", "    chunks: message::Chunks,", "    pub(super) chunks: message::Chunks,")
    edit("message.rs", "    raw: Vec<u8>,\n    overhead:", "    pub(super) raw: Vec<u8>,\n    overhead:")
    marker = "        self.remaining -= count;"
    edit("message.rs", marker, marker + "\n        crate::probe::chunk(self.raw.capacity());")
    marker = "        if !line(reader, &mut raw, LINE_WIRE)? {"
    edit("message.rs", marker, "        if count == 0 { crate::probe::enter(raw.capacity()); }\n" + marker)
    marker = "            return Some(result);"
    edit("message.rs", marker, "            crate::probe::leave(raw.capacity());\n" + marker)
    shutil.copyfile(HERE / "probe.rs", src / "src/probe.rs")
    shutil.copyfile(HERE.parents[1] / "rattle/alloc.rs", src / "src/alloc.rs")
    with (src / "src/lib.rs").open("a") as lib:
        lib.write("\nmod probe;\nfn main() { probe::run(); }\n")
    compile_rust(src, "src/lib.rs", "-o", "probe")
    subprocess.run(["./probe", variant], cwd=src, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    if args.measure:
        print("build,case,reader_bytes,n,alloc_calls,realloc_calls,requested_bytes,chunk_cap,"
              "trailer_start_cap,trailer_end_cap,post_collect_cap", flush=True)
    for variant in CASES:
        with TemporaryDirectory() as tmp:
            src = prepare(args.root.resolve(), Path(tmp), variant)
            if args.measure:
                measure(src, variant)
            else:
                print(variant, flush=True)
                check(args.root.resolve(), src)
