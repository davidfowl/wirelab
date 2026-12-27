"""Test six changes to the shared Blood request body budget and one to its probe.

The schedules must pass on the unmodified library and reject every altered
build with the message its change should cause."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library.body_budget import check

LISTENER, SHUTDOWN, SERVER = (f"src/blood/{name}.blood" for name in ("listener", "shutdown", "application"))
OWN = "RequestBodyBudget.new(budget.capacity)"
RETURN = "defer { if held && !parted { budget.release(charge) } }"
CHANGES = {
    "give a listener its own budget": (LISTENER,
        "    serve_forever(move listener, options, app, budget)",
        f"    let own = {OWN}\n    serve_forever(move listener, options, app, own)",
        "listeners, chunks need three: status 100, expected 503"),
    "give a graceful listener its own budget": (SHUTDOWN,
        "    scope {\n        let token = std.tasks.scope_token()",
        f"    let own = {OWN}\n    let budget = own\n    scope {{\n        let token = std.tasks.scope_token()",
        "listeners, chunks need three: status 100, expected 503"),
    "give each host its own budget": (LISTENER, "own: RequestBodyBudget.new(0), shared: .Some(budget)",
        f"own: {OWN}, shared: .None", "hosted connections, chunks need three: status 100, expected 503"),
    "never return a charge": (SERVER, RETURN, "defer { if held && !parted && charge == 0 { budget.release(charge) } }",
        "listeners after completion: 0 of 4 bytes free"),
    "return a charge twice": (SERVER, RETURN,
        "defer { if held && !parted { budget.release(charge); budget.release(charge) } }",
        "more bytes free than the budget holds"),
    "charge a streaming body": (SERVER, "let charge = if pull { 0 } else if", "let charge = if",
        "a streaming body left 1 bytes free"),
    "report a constant zero peak": ("tests/library/blood/body_budget.blood",
        "let most = app.most.load(std.sync.Ordering.SeqCst)", "let most: u64 = 0",
        "load: handler peak 0 after one upload, expected 3"),
}


def schedules(root):
    checks = root / "tests/library/blood"
    build = subprocess.run(["blood", "build", "-o", "checks"], cwd=checks, text=True, capture_output=True, timeout=300)
    if build.returncode:
        raise RuntimeError(build.stdout + build.stderr)
    try:
        check([checks / "checks", "--body-budget"])
    except AssertionError as error:
        return str(error)


with tempfile.TemporaryDirectory() as tmp:
    copy = Path(tmp) / "http11"
    for part in ("src/blood", "tests/library/blood"):
        shutil.copytree(ROOT / part, copy / part)
    (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
    if error := schedules(copy):
        raise RuntimeError(error)
    print("9 shared body budget checks passed")
    for name, (file, old, new, message) in CHANGES.items():
        source = (copy / file).read_text()
        if source.count(old) != 1:
            raise RuntimeError(f"cannot apply: {name}")
        (copy / file).write_text(source.replace(old, new))
        error = schedules(copy)
        (copy / file).write_text(source)
        if error is None or message not in error:
            raise RuntimeError(f"not caught: {name}: {error}")
        print("caught:", name)
