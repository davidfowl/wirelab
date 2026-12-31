"""Check nginx admission and drain on verified load applications or replay a report."""
import argparse
import csv
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from bench.soak import run
from bench.soak.origin import capacity, reload, settings
from . import soak

SERVERS = {"dotnet": "C#", "blood": "Blood", "rattle": "Rattle"}


def fingerprint(path):
    return sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class Target:
    kit: Path
    record: dict
    digest: str

    def identity(self):
        result = dict(revision=self.record["revision"], archive=self.digest, files=self.record["files"])
        if "probe_revision" in self.record:
            result["probe_revision"] = self.record["probe_revision"]
        return result


def select(records, language, revision):
    return _select(records, language, revision, records / "load" / f"{language}.json",
                   records / "archives.csv", f"load-{language}.zip")


def select_probe(records: Path, revision: str, probe_revision: str) -> Target:
    """Use the reviewed half-load archive of the revised C# writer on the original kit."""
    resources = records / "resources"
    if not probe_revision:
        raise ValueError("expected a separate Probe revision")
    return _select(records, "dotnet", revision, resources / "writer/measured.json",
                   resources / "archives.csv", "writer-half-load.zip", probe_revision)


def _select(records, language, revision, manifest, archives, name, probe_revision=None):
    kit = records / f"{language}.json"
    candidate, kit_hash = soak.read_record(kit, language, revision, probe_revision=probe_revision)
    record = json.loads(manifest.read_text())
    with archives.open() as stream:
        digest, = [r["sha256"] for r in csv.DictReader(stream) if r["name"] == name]
    if (record["kit_sha256"] != kit_hash or record["language"] != language or record["revision"] != revision
            or not re.fullmatch("[0-9a-f]{64}", digest) or record["route_args"] != soak.route_args(language)
            or record["passed"] != ["left", "longer-right"] or record.get("probe_revision") != probe_revision):
        raise ValueError("expected matching candidate, load profile and archive digest")
    if probe_revision:
        if record.get("outcome_args") != [*record["route_args"], "--outcomes"]:
            raise ValueError("expected a Probe with outcome reporting")
        for file in ("Http11.dll", "Http11.pdb"):
            if record["files"].get(str(soak.PROBE / file)) != candidate["files"][file]:
                raise ValueError("Probe uses a different library")
    return Target(kit, record, digest)


def distinct(record, digest, replacement):
    language = record["language"]
    other = replacement.record
    program = str(soak.PROGRAM[language])
    if (language != other["language"] or record["route_args"] != other["route_args"]
            or other["passed"] != ["left", "longer-right"]):
        raise ValueError("different replacement profile")
    if (record["revision"] == other["revision"] or digest == replacement.digest
            or record["files"][program] == other["files"][program]):
        raise ValueError("expected two different revisions, archives and load programs")


def validate(row, language, revision, record, digest, nginx_digest, *, across_reload=False, drain=False,
             replacement=None):
    """The saved summary cannot replace the live body and upstream log checks."""
    if (record["language"] != language or record["revision"] != revision
            or record["route_args"] != soak.route_args(language)
            or record["passed"] != ["left", "longer-right"]):
        raise ValueError("different load profile")
    name = SERVERS[language]
    if not isinstance(row, dict) or not isinstance(row.get("proxy"), dict):
        raise ValueError("missing proxy observations")
    split = row["proxy"].get("old" if across_reload else "split")
    limit = capacity.LIMIT
    if (not isinstance(split, list) or len(split) != 2
            or any(type(n) is not int or n <= 0 for n in split)
            or sum(split) != (reload.OLD if across_reload else limit) or split != sorted(split)):
        raise ValueError("expected two workers sharing the upload limit")
    # Each holder reserves two bytes. The refusal and replacement cost none.
    free = [run.BUDGET - 2 * n for n in (0, limit, limit, limit - 1, limit - 1, 0)]
    expected = dict(server=name, **settings(name), revision=revision, archive=digest,
                    nginx=nginx_digest, template=fingerprint(capacity.TEMPLATE),
                    files=record["files"], filesCheckedAfter=True, drained=True,
                    checked=limit, gets=[503, 200], free=free, last_free=run.BUDGET,
                    log_rows=limit + 2,
                    proxy=dict(held=limit, rejected=1, replacement=1, split=split))
    if drain and not across_reload:
        raise ValueError("drain requires a reload")
    if replacement is not None:
        if not drain:
            raise ValueError("a version change requires a drain")
        distinct(record, digest, replacement)
        expected["replacement"] = replacement.identity()
    if across_reload:
        old = reload.OLD
        held = [(0, 0), (old, 0), (old, 1), (old, 1), (old - 1, 1), (old - 1, 1), (0, 0)]
        del expected["last_free"]
        expected.update(template=reload.digest(), retired=2,
                        free=[[run.BUDGET - 2 * n for n in pair] for pair in held],
                        events=["held", "switched", "filled", f"refused({limit + 1})",
                                "released(1)", f"upstream({limit + 2}, 0)"],
                        proxy=dict(old=split, new=1, rejected=1, replacement=1))
        if drain:
            # After stdin EOF, only the replacement's credit can be observed.
            expected["free"][3:] = [[None, run.BUDGET - 2 * n] for n in (1, 1, 1, 0, limit, limit, 0)]
            expected["events"][3:3] = ["stopping", f"offline({old})"]
            expected["events"].extend(["drained", f"refilled({limit})", f"refused({2 * limit + 3})",
                                       f"recovered({limit})"])
            expected["proxy"].update(refilled=limit, rejected=2)
            expected.update(listener=[[1, old], [0, old], [0, old - 1]], checked=2 * limit,
                            log_rows=2 * limit + 3, gets=[503, 200, 503])
    # JSON distinguishes a count of 1 from a boolean success flag.
    if json.dumps(row, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("incomplete or different nginx capacity result")


def stage(root, archive, target):
    kit, record, digest = target.kit, target.record, target.digest
    language, revision = record["language"], record["revision"]
    probe = record.get("probe_revision")
    verified = soak.verify(archive, digest, kit, language, revision, record["harness"], probe_revision=probe)
    if verified != record:
        raise ValueError("archived app differs from load record")
    with ZipFile(archive) as source:
        for path in soak.paths(language):
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(source.read("apps/" + str(path)))
    program = root / soak.PROGRAM[language]
    if language != "dotnet":
        program.chmod(0o700)
    candidate, _ = soak.read_record(kit, language, revision, probe_revision=probe)

    def check_files():
        if (soak.files(root, candidate) != record["files"] or fingerprint(archive) != digest
                or fingerprint(kit) != record["kit_sha256"]):
            raise ValueError("load app, archive or kit differs")

    return (["dotnet", str(program)] if language == "dotnet" else [str(program)]), check_files


def exercise(root, archive, kit, record, digest, nginx, nginx_digest, row, *, across_reload=False, drain=False,
             replacement=None, replacement_archive=None):
    if (replacement is None) != (replacement_archive is None) or (replacement and not (across_reload and drain)):
        raise ValueError("a replacement requires two archives, reload and drain")
    command, check_original = stage(root, archive, Target(kit, record, digest))
    checks = [check_original]
    next_command = None
    if replacement is not None:
        distinct(record, digest, replacement)
        next_command, check_next = stage(root / "replacement", replacement_archive, replacement)
        checks.append(check_next)
        row["replacement"] = replacement.identity()

    def check_inputs():
        for check_files in checks:
            check_files()
        if (fingerprint(nginx) != nginx_digest
                or (reload.digest() if across_reload else fingerprint(capacity.TEMPLATE)) != row["template"]):
            raise ValueError("nginx or template differs")

    check_inputs()
    name = row["server"]
    previous = run.SERVERS[name]
    run.SERVERS[name] = command
    try:
        if across_reload:
            reload.check(name, nginx, row, drain=drain, replacement=next_command)
        else:
            capacity.check(name, nginx, row)
    finally:
        run.SERVERS[name] = previous
        check_inputs()
        row["filesCheckedAfter"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=SERVERS, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--records", type=Path, required=True)
    parser.add_argument("--nginx-digest", required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--nginx", type=Path)
    parser.add_argument("--reload", action="store_true", help="hold the shared cap across nginx reload")
    parser.add_argument("--drain", action="store_true", help="stop the old origin during reload, then refill")
    parser.add_argument("--replacement-records", type=Path)
    parser.add_argument("--replacement-revision")
    parser.add_argument("--replacement-archive", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path)
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.drain and not args.reload:
        parser.error("--drain requires --reload")
    language, revision = args.language, args.revision
    if not re.fullmatch("[0-9a-f]{64}", args.nginx_digest):
        parser.error("expected nginx digest")
    current = select(args.records, language, revision)
    kit, record, digest = current.kit, current.record, current.digest
    replacement = None
    if args.replacement_records or args.replacement_revision or args.replacement_archive:
        if not (args.drain and args.replacement_records and args.replacement_revision):
            parser.error("replacement requires --drain and both replacement records and revision")
        if bool(args.replacement_archive) != bool(args.output):
            parser.error("supply the replacement archive only for a live check")
        replacement = select(args.replacement_records, language, args.replacement_revision)
        distinct(record, digest, replacement)
    options = dict(across_reload=args.reload, drain=args.drain, replacement=replacement)
    expected = language, revision, record, digest, args.nginx_digest
    if args.replay:
        if args.archive or args.nginx:
            parser.error("replay takes no programs")
        validate(json.loads(args.replay.read_text()), *expected, **options)
        return
    if not args.archive or not args.nginx:
        parser.error("live check needs --archive and --nginx")
    name = SERVERS[language]
    row = dict(server=name, **settings(name), revision=revision, archive=digest, files=record["files"],
               nginx=args.nginx_digest, template=reload.digest() if args.reload else fingerprint(capacity.TEMPLATE),
               filesCheckedAfter=False,
               free=[], gets=[], checked=0, drained=False)
    with TemporaryDirectory() as tmp, args.output.open("x") as output:
        try:
            exercise(Path(tmp).resolve(), args.archive, kit, record, digest,
                     args.nginx.resolve(), args.nginx_digest, row, replacement_archive=args.replacement_archive,
                     **options)
            validate(row, *expected, **options)
        finally:
            print(json.dumps(row, indent=2), file=output)


if __name__ == "__main__":
    main()
