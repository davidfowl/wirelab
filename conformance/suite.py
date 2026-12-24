"""Replay trusted HTTP/1.1 adapters and emit a JSON coverage report on stdout."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sys

import run


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate JSON key {key}")
        result[key] = value
    return result


def strings(items):
    return isinstance(items, list) and items and all(isinstance(x, str) and x.strip() for x in items)


def plans(config, required, full):
    require(isinstance(config, dict) and set(config) == {"version", "candidates"}
            and config["version"] == 1 and isinstance(config["candidates"], list)
            and config["candidates"], "expected a version 1 manifest with candidates")
    groups_by_name = {}
    for item in config["candidates"]:
        require(isinstance(item, dict) and set(item) == {"name", "adapters"}, "expected name and adapters")
        name = item["name"]
        require(isinstance(name, str) and name.strip() and name not in groups_by_name, "missing or duplicate candidate")
        require(isinstance(item["adapters"], list) and item["adapters"], f"{name} needs adapters")
        groups = groups_by_name[name] = {}
        for adapter in item["adapters"]:
            require(isinstance(adapter, dict) and not set(adapter) - {"profiles", "command", "port", "slots"}
                    and strings(adapter.get("profiles")) and strings(adapter.get("command")),
                    f"{name} needs profiles and an argument array")
            port = adapter.get("port", 0)
            require(type(port) is int and 0 <= port <= 65535, f"{name} invalid port")
            slots = adapter.get("slots")
            if "slots" in adapter:
                require(adapter["profiles"] == ["pressure"] and type(slots) is int and 2 <= slots <= 256,
                        f"{name} invalid pressure slots")
            for profile in adapter["profiles"]:
                require(profile in run.PROFILES and profile not in groups, f"{name} unknown or repeated {profile}")
                groups[profile] = (adapter["command"], port, slots)
        missing = set(run.PROFILES if name in full else required) - groups.keys()
        require(not missing, f"{name} missing required profiles {sorted(missing)}")
    unknown = set(full) - groups_by_name.keys()
    require(not unknown, f"missing required candidates {sorted(unknown)}")
    return groups_by_name


def replay(plan, cases):
    rows = []
    for profile in run.PROFILES:
        selected = [c for c in cases if c["id"].startswith(profile + ".")]
        row = dict(profile=profile, status="untested", passedSchedules=0, results=[],
                   untested=[case["id"] for case in selected])
        rows.append(row)
        if profile not in plan:
            continue
        command, port, slots = plan[profile]
        if slots is not None:
            selected = [dict(c, slots=slots) for c in selected]
            row["slots"] = slots
        row.update(command=command, port=port, status="failed")
        try:
            with closing(run.observe(profile, selected, command, port)) as results:
                for result in results:
                    row["results"].append(result)
                    require(row["untested"] and result["id"] == row["untested"][0], "unexpected case order")
                    row["untested"].pop(0)
                    if not result["passed"]:
                        break
                    require(result["schedules"] > 0, "empty schedule")
                    row["passedSchedules"] += result["schedules"]
                else:
                    require(not row["untested"], "incomplete observer results")
                    row["status"] = "passed"
        except (OSError, RuntimeError, ValueError) as exc:
            row["error"] = str(exc)
    return rows


def digest(data):
    return hashlib.sha256(data).hexdigest()


def report(manifest, vectors, required, full=()):
    candidates = plans(json.loads(manifest, object_pairs_hook=unique), required, full)
    spec = json.loads(vectors, object_pairs_hook=unique)
    require(spec["version"] == 1, "unsupported vector version")
    ids = [c["id"] for c in spec["cases"]]
    require(strings(ids) and len(set(ids)) == len(ids) and all("." in name for name in ids)
            and {name.split(".", 1)[0] for name in ids} == set(run.PROFILES),
            "each profile needs uniquely named cases")
    results = {name: replay(plan, spec["cases"]) for name, plan in candidates.items()}
    rows = [row for candidate in results.values() for row in candidate]
    return dict(version=1, manifestSha256=digest(manifest), vectorsSha256=digest(vectors),
                shutdownSha256=digest(Path(run.__file__).with_name("shutdown.py").read_bytes()),
                observerSha256=digest(Path(run.__file__).read_bytes()), suiteSha256=digest(Path(__file__).read_bytes()),
                required=sorted(set(required)), requireAllFor=sorted(set(full)), candidates=results,
                passedSchedules=sum(row["passedSchedules"] for row in rows),
                failedProfiles=sum(row["status"] == "failed" for row in rows),
                untestedProfiles=sum(row["status"] == "untested" for row in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--require", choices=run.PROFILES, action="append", default=[])
    parser.add_argument("--require-all-for", metavar="NAME", action="append", default=[],
                        help="require this named candidate and every profile on it")
    args = parser.parse_args()
    try:
        result = report(args.manifest.read_bytes(), run.CASES.read_bytes(), args.require, args.require_all_for)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    for name, rows in result["candidates"].items():
        print(name, *(f"{r['profile']}={r['status']}({r['passedSchedules']})" for r in rows), file=sys.stderr)
        for row in rows:
            if row["status"] == "failed":
                print(name, row["profile"], row.get("error") or row["results"][-1], file=sys.stderr)
    return int(result["failedProfiles"] > 0)


if __name__ == "__main__":
    sys.exit(main())
