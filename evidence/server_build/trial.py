"""Pin a planned origin trial to a retained load ZIP. Default to offline inspection."""
import argparse
from contextlib import contextmanager
import csv
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from bench.soak import run
from bench.soak.origin import admission, demand, proxied, resources, trial as scoring
from . import check, soak
from .edge import SERVERS, fingerprint, select_probe

ROOTS = {"left": "apps/", "longer-right": "apps/longer-right/"}


def selected(records, archive, revision, language, root, *, probe_revision=None):
    """Use the reviewer's records and revision independently of the plan."""
    if probe_revision is not None:
        if language != "dotnet":
            raise ValueError("--probe-revision only applies to C#")
        target = select_probe(records, revision, probe_revision)
        kit, record, digest = target.kit, target.record, target.digest
    else:
        kit = records / f"{language}.json"
        record = json.loads((records / "load" / kit.name).read_text())
        with (records / "archives.csv").open() as source:
            digest, = [r["sha256"] for r in csv.DictReader(source) if r["name"] == f"load-{language}.zip"]
    # Pin both workload inputs from the reviewed local record, never the ZIP or plan.
    if soak.verify(archive, digest, kit, language, revision, record["harness"],
                   probe_revision=record.get("probe_revision")) != record:
        raise ValueError("different retained load manifest")
    lines = (records / "interop/SHA256SUMS").read_text().splitlines()
    nginx, = [line.split()[0] for line in lines if line.endswith("  peers/nginx/objs/nginx")]
    template = proxied.TEMPLATE.relative_to(check.ROOT)
    data = subprocess.check_output(["git", "show", f"{revision}:{template}"], cwd=check.ROOT)
    program = soak.PROGRAM[language]
    paths = [program, program.with_name("Http11.dll")] if language == "dotnet" else [program]
    return dict(server=SERVERS[language], nginx=nginx, template=sha256(data).hexdigest(),
                app={p.name: record["files"][str(p)] for p in paths},
                candidate=dict(record, archive_sha256=digest, root=root))


@contextmanager
def staged(expected, records, archive, nginx):
    """Launch only from a fresh tree. Keep the full inventory for the post-drain check."""
    candidate = expected["candidate"]
    language, name = candidate["language"], expected["server"]
    kit, digest = soak.read_record(records / f"{language}.json", language, candidate["revision"],
                                   probe_revision=candidate.get("probe_revision"))
    if digest != candidate["kit_sha256"]:
        raise ValueError("changed candidate kit")
    with TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        with ZipFile(archive) as source:
            for path in soak.paths(language):
                (base / path).parent.mkdir(parents=True, exist_ok=True)
                (base / path).write_bytes(source.read(ROOTS[candidate["root"]] + str(path)))
        program = base / soak.PROGRAM[language]
        if language != "dotnet":
            program.chmod(0o700)
        command = (["dotnet"] if language == "dotnet" else []) + [str(program)]

        def verify():
            # Compare the actual argument builder with the route test, ignoring
            # only the ephemeral port. Native worker count and slots differ.
            args = admission.command(name, 0, proxied.WORKERS, run.BUDGET,
                                     connections=proxied.settings(name)["connections"])
            if (args != [*command, "0", *candidate["route_args"]]
                    or fingerprint(archive) != candidate["archive_sha256"]
                    or soak.files(base, kit) != candidate["files"]
                    or any(expected[k] != v for k, v in proxied.inputs(name, nginx).items())):
                raise ValueError("changed origin program, archive or proxy inputs")
            return expected

        previous = run.SERVERS[name]
        run.SERVERS[name] = command.copy()
        try:
            yield verify
        finally:
            run.SERVERS[name] = previous


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--probe-revision", help="full commit of the separately measured C# writer")
    parser.add_argument("--language", choices=SERVERS, required=True)
    parser.add_argument("--root", choices=ROOTS, required=True)
    parser.add_argument("--records", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--nginx", type=Path, help="required for inspection and local capture")
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--origin-group", type=Path, help="existing empty delegated cgroup v2 leaf for capture")
    parser.add_argument("--samples", type=Path, help="new CPU and memory output for capture")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--capture", type=Path, metavar="TRAFFIC")
    mode.add_argument("--replay", type=Path, nargs=2, metavar=("TRAFFIC", "SAMPLES"))
    args = parser.parse_args()
    if bool(args.capture) != bool(args.origin_group) or bool(args.capture) != bool(args.samples):
        parser.error("provide --origin-group and --samples together with --capture")
    if (args.capture or args.replay) and not args.plan:
        parser.error("capture and replay require --plan")
    if bool(args.nginx) == bool(args.replay):
        parser.error("provide --nginx only for inspection and capture")
    try:
        expected = selected(args.records, args.archive, args.revision, args.language, args.root,
                            probe_revision=args.probe_revision)
        if args.replay:
            result = scoring.score(args.plan, *args.replay, candidate_inputs=expected)
            print(json.dumps(result, indent=2))
            return scoring.status(result)
        with staged(expected, args.records, args.archive, args.nginx) as verify:
            if args.plan:
                plan, _ = scoring.read_plan(args.plan)
                scoring.check_candidate(plan, expected)
            if args.capture:
                missed = proxied.measure(expected["server"], args.nginx, plan["rate"],
                                         demand.SECONDS * demand.PERIODS, args.capture,
                                         start_ns=plan["driver_start_ns"], plan_path=args.plan,
                                         verify_candidate=verify, origin_group=args.origin_group, samples=args.samples)
                result = scoring.score(args.plan, args.capture, args.samples, candidate_inputs=expected)
                print(json.dumps(result, indent=2))
                return missed or scoring.status(result)
            print(json.dumps(verify(), indent=2))
            return 0
    except resources.WrongHost as error:
        print(json.dumps(dict(rejected=str(error))))
        return 1
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, EOFError,
            BadZipFile, RuntimeError, subprocess.SubprocessError) as error:
        print(json.dumps(dict(incomplete=type(error).__name__, reason=str(error))))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
