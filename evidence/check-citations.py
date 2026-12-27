"""Check optional comparison submodule pins and the source lines we cite."""
import argparse
from collections import Counter
from pathlib import Path
import re
import subprocess

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--pins-only", action="store_true", help="check the index without downloading sources")
parser.add_argument("--rattle", type=Path, help="also check library lines in a Rattle toolchain checkout")
args = parser.parse_args()


def git(*args, cwd=root):
    return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()


repos = {}
expected = {}
for line in (root / "evidence/sources.lock").read_text().splitlines():
    name, _, rev = line.split()
    path = "comparison/sources/" + name.split("/")[-1]
    if path in expected or not re.fullmatch("[0-9a-f]{40}", rev):
        raise SystemExit(f"Invalid or duplicate pin for {name}")
    expected[path] = rev
    config = ("config", "-f", ".gitmodules", "--get")
    if (git(*config, f"submodule.{path}.path") != path or
            git(*config, f"submodule.{path}.url") != f"https://github.com/{name}.git"):
        raise SystemExit(f"Unexpected submodule path or URL for {name}")
    repos[name] = root / path, rev

links = {}
for entry in git("ls-files", "--stage", "--", "comparison/sources").splitlines():
    info, path = entry.split("\t", 1)
    mode, rev, stage = info.split()
    if mode == "160000" and stage == "0":
        links[path] = rev
if links != expected:
    raise SystemExit("Submodule index differs from evidence/sources.lock. Check git submodule status --cached.")

# Runtime links cite the compiler checkout, which is independent of the
# HTTP comparison submodules. Always check that the pinned revision agrees.
setup = (root / "scripts/setup-rattle.sh").read_text()
[rattle_rev] = re.findall(r"^rattle_commit=([0-9a-f]{40})$", setup, re.MULTILINE)
[rattle_sha] = re.findall(r"^rattle_sha=([0-9a-f]{64})$", setup, re.MULTILINE)
record = (root / "evidence/rattle-bootstrap.log").read_text().splitlines()
for stage in ("stage4", "stage5"):
    if f"{rattle_sha}  ../.tools/rattle/rattle/build/{stage}/rattle" not in record:
        raise SystemExit(f"Rattle compiler digest disagrees with {stage}")
if args.rattle:
    if git("rev-parse", "HEAD", cwd=args.rattle) != rattle_rev:
        raise SystemExit(f"Expected Rattle toolchain {rattle_rev}")

if args.pins_only:
    print(f"{len(links)} submodule paths, URLs and revisions match evidence/sources.lock")
    raise SystemExit()

for name, (path, rev) in repos.items():
    if not (path / ".git").exists():
        raise SystemExit(f"Missing {name}. Run bash evidence/clone-sources.sh from the repository root.")
    actual = git("rev-parse", "HEAD", cwd=path)
    if actual != rev:
        raise SystemExit(f"{name} has {actual}, expected {rev}")

if args.rattle:
    repos["anthropics/rattle"] = args.rattle, rattle_rev


def source_lines(path, file):
    target = path / file
    if target.is_file():
        return len(target.read_bytes().splitlines())
    # A runtime citation can fall outside the HTTP source cone. Only
    # skip-worktree entries may use the pinned blob, never a local deletion.
    # A partial clone can fetch that one file on demand.
    if (not target.exists() and
            git("config", "--bool", "--default", "false", "core.sparseCheckout", cwd=path) == "true" and
            git("ls-files", "-t", "--", file, cwd=path) == f"S {file}"):
        return len(subprocess.check_output(["git", "cat-file", "blob", "HEAD:" + file], cwd=path).splitlines())
    return 0


pattern = re.compile(r"https://github.com/([^/]+/[^/]+)/blob/([0-9a-f]{40})/([^# )]+)#L(\d+)(?:-L(\d+))?")
counts = Counter()
errors = []
runtime_pins = 0
documents = [
    *sorted((root / "spec").glob("*.md")), *sorted((root / "evidence").glob("*.md")),
    root / "walkthrough.html", root / "docs/JOURNAL.md", root / "tla/README.md",
]
for doc in documents:
    for match in pattern.finditer(doc.read_text()):
        name, rev, file, start, end = match.groups()
        if name == "anthropics/rattle" and not args.rattle and rev == rattle_rev:
            runtime_pins += 1
            continue
        if name not in repos:
            errors.append(f"{doc.name} unrecognized upstream pin {match.group()}")
            continue
        path, pin = repos[name]
        if (pin != rev or not 1 <= int(start) <= int(end or start) <= source_lines(path, file) or
                subprocess.run(["git", "diff", "--quiet", "HEAD", "--", file], cwd=path).returncode):
            errors.append(f"{doc.name} {match.group()}")
        counts[name] += 1

if errors:
    raise SystemExit("\n".join(errors))
if counts.keys() != repos.keys():
    raise SystemExit(f"Uncited repos: {repos.keys() - counts.keys()}")
print(sum(counts.values()), "pinned line references checked in spec, evidence, walkthrough, journal and TLA+ notes")
for name in sorted(counts):
    print(name, counts[name])
if runtime_pins:
    print(f"{runtime_pins} Rattle runtime references checked by revision only. Supply --rattle PATH to verify lines.")
