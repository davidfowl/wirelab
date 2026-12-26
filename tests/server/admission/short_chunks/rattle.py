"""Private native Rattle adapters for the held chunked reservation (#158)."""
import os
from pathlib import Path
import shutil
import subprocess

from evidence.rattle_probe import PROJECT, ROOT, replace


def stage(work: Path, refund: bool) -> Path:
    # Preserve the relative override in MODULE.bazel and the toolchain's
    # sibling antt and x86-model sources. Never copy an old Bazel output.
    folder = work.resolve() / ("rattle-refund" if refund else "rattle-baseline")
    project = folder / "repo/src/rattle"
    shutil.copytree(PROJECT, project, ignore=shutil.ignore_patterns("bazel-*"))
    tools = folder / ".tools"
    tools.mkdir()
    (tools / "rattle").symlink_to((ROOT.parent / ".tools/rattle").resolve(strict=True),
                                 target_is_directory=True)
    handler = project / "checks/handler.rs"
    options = "max_body_bytes: 3, max_buffered_body_bytes: 4"
    handler.write_text(replace(handler.read_text(), options, options.replace(": 3", ": 4")))
    if refund:
        source = project / "src/lib.rs"
        text = replace(source.read_text(), "let Some(_reservation) = self.reserve(bytes)",
                       "let Some(mut _reservation) = self.reserve(bytes)")
        # Charge the full bound until decoding succeeds. Return just the
        # spare byte now and leave the other three to Reservation::drop.
        dispatch = "            // RFC 9112 §9.3.2. Dispatch is sequential"
        source.write_text(replace(text, dispatch, """            if h.mode == policy::Mode::Chunks && _reservation.bytes == 4 && body.len() == 3 {
                _reservation.bytes = 3;
                _reservation.available.fetch_add(1, Ordering::Relaxed);
            }
""" + dispatch))
    return project


def build(work: Path, refund: bool) -> list[str]:
    project = stage(work, refund)
    compiler = project / "../../../.tools/rattle/rattle/build/rattle"
    if not os.access(compiler, os.X_OK):
        raise RuntimeError("Build the native Rattle compiler before running the short chunk check")
    cache = Path(os.environ["XDG_CACHE_HOME"]) / "bazel"
    subprocess.run(["bazel", f"--output_user_root={cache}", f"--output_base={project.parents[2] / 'out'}",
                    "--batch", "build", "--lockfile_mode=error", ":handler_checks"],
                   cwd=project, check=True)
    binary = project / "bazel-bin/handler_checks"
    subprocess.run(["cmp", binary, binary.with_suffix(".verdict")], check=True)
    return [str(binary)]
