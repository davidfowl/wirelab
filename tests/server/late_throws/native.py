"""Check #193's two published late-failure schedules on native adapters."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

from evidence.rattle_probe import ROOT, replace
from tests.library.outcomes import DEADLINES, group


def remove_guard(path, guard):
    path.write_text(replace(path.read_text(), guard, ""))


def blood(work, altered):
    for name in ("src/blood", "tests/library/blood"):
        (work / name).mkdir(parents=True)
        for path in (ROOT / name).glob("[!.]*.blood"):
            shutil.copy(path, work / name)
    (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
    if altered:
        remove_guard(work / "src/blood/outcomes.blood",
                     "    if std.sys.Clock.now() >= exchange.until { return exchange.phase }\n")
    app = work / "tests/library/blood"
    subprocess.run(["blood", "build", "-o", "checks"], cwd=app, check=True, timeout=240)
    return app / "checks"


def rattle(work, altered):
    project = work / "repo/src/rattle"
    shutil.copytree(ROOT / "src/rattle", project, ignore=shutil.ignore_patterns("bazel-*"))
    tools = work / ".tools"
    tools.mkdir()
    (tools / "rattle").symlink_to((ROOT.parent / ".tools/rattle").resolve(strict=True))
    if altered:
        remove_guard(project / "src/lib.rs",
                     "        if self.output.budget.remaining() == 0 { return Err(ExchangeOutcome::ResponseTimeout); }\n")
        remove_guard(project / "src/server_handoff.rs",
                     "        if channel.budget.remaining() == 0 { return Err(ExchangeOutcome::HandoffTimeout); }\n")
    cache = Path(os.environ["XDG_CACHE_HOME"]) / "bazel"
    subprocess.run(["bazel", f"--output_user_root={cache}", f"--output_base={work / 'out'}",
                    "--batch", "build", "--lockfile_mode=error", ":handler_checks"],
                   cwd=project, check=True)
    binary = project / "bazel-bin/handler_checks"
    subprocess.run(["cmp", binary, binary.with_suffix(".verdict")], check=True)
    return binary


def check(build, altered):
    with tempfile.TemporaryDirectory() as directory:
        binary = build(Path(directory), altered)
        for phase, name in (("write", "producer fails late"), ("handoff", "callback fails late")):
            case, = [c for c in DEADLINES[phase] if c[0] == name]
            expected = case[3]
            if expected != ["ResponseTimeout" if phase == "write" else "HandoffTimeout"]:
                raise ValueError("Unexpected late-failure oracle")
            if altered:
                case = (*case[:3], ["ApplicationFailed"])
            group([str(binary), "--outcomes"], [case], **{phase: True})
            print(build.__name__, name, "expected", expected[0], "observed", case[3][0], flush=True)


if __name__ == "__main__":
    language, = sys.argv[1:]
    for altered in (False, True):
        check({"blood": blood, "rattle": rattle}[language], altered)
