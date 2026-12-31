"""Render the per-case test map or run the distinct, indexed regressions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent


def render(index, base="../"):
    rows = index["records"]
    linked = [r for r in rows.values() if r["lean"] and r["regression"] and r["related_control"]]
    tests = {r["regression"] for r in linked}
    wire = [r for r in linked if r["regression"].startswith("tests/")]
    rattle = sum(bool(r["component_proof"]) for r in rows.values())
    models = sum(bool(r["tla"]) for r in rows.values())
    proved = sum(r["end_to_end_prevention_proved"] for r in rows.values())

    def link(name, path):
        return f"[{name}]({base}{path})" if path else "—"

    lines = [
        "# Tests and proofs by CVE", "",
        f"Of **{len(rows)} selected records**, **{len(linked)}** link to a Lean property, a regression "
        f"and a related control. Primary regressions include **{len(wire)} socket mappings** "
        f"and **{len(linked)-len(wire)} model-only** across **{len(tests)} distinct suites**.",
        "",
        f"**{rattle}** have native Rattle component proofs, **{models}** have bounded TLA+ checks and "
        f"**{proved}** have end-to-end prevention proofs. These counts overlap. A row describes a related "
        "local rule. It gives no assurance that we reproduced the original incident, patch or deployment.",
        "",
        "The " + link("case ledger", "evidence/CASES.md") + " separates RFC text, local policy and missing links. "
        "The " + link("index", "evidence/case-index.json") + " records sources, versions, proof scope and mutations. "
        "A dash means the index has no evidence for that column. Records can come from different builds.",
        "",
        "The two ASP.NET Core records have a public test and altered builds that must fail it. Their advisories do not "
        "confirm a cause, so we attribute no proved property to them and they are outside the "
        f"{len(linked)}. [What remains open](#what-remains-open-for-each-case) says which nearby rule is proved.",
        "",
        "The " + link("server matrix", "evidence/CVE-MATRIX.md") + " says which of the C#, Blood and Rattle "
        "servers passed each regression, and whether the test used the fixture or the public library.",
        "",
        "| Case and component | Regression | Control | Lean | Rattle component | TLA+ | Evidence |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for uid, row in sorted(rows.items()):
        test, control, lemma = row["regression"], row["related_control"], row["lean"]
        components = (row["component_proof"] or {}).get("native_components", [])
        model = row["tla"]
        checks = []
        if test:
            checks.append(link(Path(test).stem if test.startswith("tests/") else "model only", test))
        library = row.get("library_regression") or (row["component_proof"] or {}).get("library_regression")
        if library:
            checks.append(link("library", library))
        columns = [
            row["source_markdown"], " · ".join(checks) or "—",
            link(Path(control).stem, control) if control else "—",
            link(lemma, "lean/" + lemma.split(".")[0] + ".lean") if lemma else "—",
            " · ".join(link(Path(c["source"]).parts[-3], c["log"]) for c in components) or "—",
            link(model["property"], model["source"]) if model else "—",
            link("record", row["evidence"]),
        ]
        lines.append("| " + " | ".join(columns) + " |")
    lines += ["", "### What remains open for each case?", ""]
    for uid, row in sorted(rows.items()):
        # Keep the ledger's wording and resolve its evidence-relative links in GitHub issues.
        def rewrite(match):
            path = match[1]
            if path.startswith("https://"):
                return match[0]
            return "](" + base + (path[3:] if path.startswith("../") else "evidence/" + path) + ")"
        limits = re.sub(r"\]\(([^)]+)\)", rewrite, row["evidence_limits_markdown"])
        lines.append(f"- **{uid}** {row['project_policy']} {limits}")
    lines += ["", "### Recheck the mapping and run the regressions", "",
              "After the [native build](" + base + "evidence/NATIVE.md), run from the project root", "",
              "```sh", "source env.sh", "python evidence/case_index.py --check",
              "python evidence/case_tests.py --run", "```", "",
              "The first command after setup checks references and the generated table. The runner exercises "
              "each distinct primary regression once. Most use the protocol fixtures. Run the full "
              "`./verify.sh native` separately for native proofs, mutation controls and public library coverage.", ""]
    return "\n".join(lines)


def run(index):
    if not __debug__ or os.environ.get("PYTHONOPTIMIZE"):
        raise RuntimeError("regressions require Python assertions")
    wire = Path("src/rattle/bazel-bin/wire")
    if wire.read_bytes() != wire.with_suffix(".verdict").read_bytes():
        raise ValueError("Rattle wire differs from its native verdict")
    for path in (Path("src/csharp/bin/Release/net11.0/Direct.dll"), Path("src/blood/wire"), wire):
        print(path, hashlib.sha256(path.read_bytes()).hexdigest(), flush=True)
    suites = {}
    for uid, row in index["records"].items():
        if row["regression"]:
            suites.setdefault(row["regression"], []).append(uid)
    for path, cases in sorted(suites.items()):
        if re.fullmatch(r"tests/[a-z_]+/[a-z_]+\.py", path):
            args = ["-m", path[:-3].replace("/", ".")]
        elif path == "tla/check-pool.py":
            args = [path]
        else:
            raise ValueError(path)
        print("RUN", path, *cases, flush=True)
        subprocess.run([sys.executable, "-u", *args], check=True, env=dict(os.environ, RATTLE_EXE=str(wire)))
        print("OK", path, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--github", action="store_true", help="print issue Markdown pinned to HEAD")
    group.add_argument("--run", action="store_true", help="run the indexed primary regressions")
    args = parser.parse_args()
    os.chdir(PROJECT)
    subprocess.run([sys.executable, "evidence/case_index.py", "--check"], check=True, stdout=sys.stderr)
    index = json.loads((ROOT / "case-index.json").read_text())
    if args.github:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        print(render(index, f"https://github.com/davidfowl/wirelab/blob/{revision}/"), end="")
    else:
        run(index)
