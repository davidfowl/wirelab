"""Rebuild the native public probe with a changed field reader or close decision."""
import argparse
import os
from pathlib import Path
from runpy import run_path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "src/rattle"
OUT = Path("bazel-out/k8-fastbuild/bin")
sys.path.insert(0, str(ROOT))
from verification.upgrade_quota import check_reset
from verification.close_control import scope_control
from conformance import close_policy as closing


def reset_counter(work):
    path = work / "src/message.rs"
    source = path.read_text()
    counter = "    let mut empty_protocols = 0;\n"
    arm = '            "upgrade" if response_to.is_none() || status == 101 => {\n'
    if source.count(counter) != 1 or source.count(arm) != 1:
        raise ValueError("Missing Upgrade accumulator")
    path.write_text(source.replace(counter, "").replace(arm, arm + "            " + counter))


def hide_closing_101(work, pass_head):
    path = work / "src/client_handoff.rs"
    source = path.read_text()
    original = "outbound::switch_close(tunnel, h.status, h.close, allow_close)"
    if source.count(original) != 1:
        raise ValueError("Missing Rattle close decision")
    # Preserve both contracts, but pass an incorrect close flag.
    path.write_text(source.replace(original, "outbound::switch_close(tunnel, h.status, "
                                   "h.close && !(allow_close && h.status == 101), allow_close)"))


    # The shared reader rejects every closing 1xx before this call.
    # Keep that independent check for the first run. In the second run
    # allow only 101 to reach the altered caller with its close flag set.
    if pass_head:
        path = work / "src/message.rs"
        source = path.read_text()
        original = "response_to.is_some() && status < 200 && close"
        if source.count(original) != 1:
            raise ValueError("Missing early 1xx close check")
        path.write_text(source.replace(original, original + " && status != 101"))


def replay(work, base, graph, control="quota"):
    # Reuse the exact checked dependencies of the original verdict,
    # including the upgrade contract. Only the caller changes.
    (work / OUT).mkdir(parents=True)
    for dependency in ("external", "clock", "reset", "chain", "upgrade", "lines", "framing",
                       "outbound", "declaration"):
        (work / OUT / dependency).symlink_to((base / OUT / dependency).resolve(strict=True))
    (work / "external").symlink_to((base / "external").resolve(strict=True))
    for directory in ("src", "proofs", "checks"):
        shutil.copytree(PROJECT / directory, work / directory)
    if control != "quota":
        hide_closing_101(work, control == "both")
    else:
        reset_counter(work)

    targets = {t["id"]: t["label"] for t in graph["targets"]}
    for name, stages in (("http11", ["Interface", "Bodies", "Contracts", "Theorem", "Typing"]),
                         ("handler_checks", ["Bodies", "Theorem", "Verdict"])):
        for stage in stages:
            [action] = [a for a in graph["actions"] if targets[a["targetId"]] == "//:" + name
                        and a["mnemonic"] == "Rattle" + stage]
            args = action["arguments"]
            if args[:4] != [str(OUT / "external/rattle+/rattle"), stage.lower(), "--crate-name", name]:
                raise ValueError("Unexpected action for " + name)
            env = dict(os.environ, **{v["key"]: v["value"] for v in action.get("environmentVariables", [])})
            print("Replaying", name, stage, flush=True)
            subprocess.run(args, cwd=work, env=env, check=True, timeout=600)
            # This temporary replay never repeats an action. Release its
            # private incremental cache before starting the next stage.
            cache = work / OUT / f"{name}.{stage.lower()}.cache"
            if cache.is_dir() and not cache.is_symlink():
                shutil.rmtree(cache)
    changed = work / OUT / "handler_checks.verdict"
    original = base / OUT / "handler_checks.verdict"
    if original.read_bytes() != original.with_suffix("").read_bytes():
        raise ValueError("Baseline does not match native verdict")
    if changed.read_bytes() == original.read_bytes():
        raise ValueError("Unchanged probe")
    binary = work / "altered"
    shutil.copyfile(changed, binary)
    binary.chmod(0o700)
    if control == "caller":
        print("Reader still rejects closing 101.", closing.check([str(binary), "--handoff"]), "schedules passed.")
    elif control == "both":
        scope_control([str(binary)])
    else:
        check_reset([str(original.with_suffix(""))], [str(binary)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", type=Path, default=(PROJECT / "bazel-out").resolve().parent)
    parser.add_argument("--close-policy", action="store_true", help="pass the wrong close flag on a 101")
    args = parser.parse_args()
    base = args.base.resolve()
    plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
    graph = plan["query"](PROJECT)
    plan["audit"](graph, PROJECT)
    for control in (("caller", "both") if args.close_policy else ("quota",)):
        with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as tmp:
            replay(Path(tmp), base, graph, control)
