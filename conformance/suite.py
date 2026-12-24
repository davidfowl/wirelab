"""Replay trusted HTTP/1.1 adapters and emit a JSON coverage report on stdout."""
import argparse
from contextlib import closing
from typing import NamedTuple
from types import ModuleType
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import download
import source
import request_body
import pipeline
import pipeline_handoff
import pipeline_write
import pipeline_pressure
import switch_failure
import handoff
import close_policy
import tunnel
import forward
import server_handoff
import run
import window
import upgrade_fields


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


class Probe(NamedTuple):
    key: str
    plural: str
    label: str
    module: ModuleType

    @property
    def title(self):
        return self.key[0].upper() + self.key[1:]

    @property
    def totals(self):
        return self.plural[0].upper() + self.plural[1:]


# Keep the CLI, manifest validation, adapter dispatch and result totals in
# sync. Python keyword names predate some of the JSON capability names.
PROBES = {
    "close_policies": Probe("closePolicy", "closePolicies", "close policy", close_policy),
    "forwards": Probe("forward", "forwards", "forward", forward),
    "tunnels": Probe("tunnel", "tunnels", "tunnel", tunnel),
    "switches": Probe("handoff", "handoffs", "handoff", handoff),
    "server_switches": Probe("serverHandoff", "serverHandoffs", "server handoff", server_handoff),
    "downloads": Probe("download", "downloads", "download", download),
    "sources": Probe("source", "sources", "source", source),
    "request_bodies": Probe("requestBody", "requestBodies", "request body", request_body),
    "pipelines": Probe("pipeline", "pipelines", "pipeline", pipeline),
    "pipeline_switches": Probe("pipelineHandoff", "pipelineHandoffs", "pipeline handoff", pipeline_handoff),
    "switch_failures": Probe("switchFailure", "switchFailures", "switch failure", switch_failure),
    "pipeline_pressure": Probe("pipelinePressure", "pipelinePressureTests", "pipeline pressure", pipeline_pressure),
    "pipeline_writes": Probe("pipelineWrite", "pipelineWrites", "pipeline write", pipeline_write),
}


def plans(config, required, full, reads=(), **requirements):
    require(requirements.keys() <= PROBES.keys(), "unknown adapter requirement")
    require(isinstance(config, dict) and set(config) == {"version", "candidates"}
            and config["version"] == 1 and isinstance(config["candidates"], list)
            and config["candidates"], "expected a version 1 manifest with candidates")
    groups_by_name = {}
    probes = {"controlledReads"} | {probe.key for probe in PROBES.values()}
    for item in config["candidates"]:
        require(isinstance(item, dict) and {"name", "adapters"} <= set(item) <= {"name", "adapters"} | probes,
                "expected name, adapters and optional " + ", ".join(sorted(probes)))
        name = item["name"]
        require(isinstance(name, str) and name.strip() and name not in groups_by_name, "missing or duplicate candidate")
        for probe in probes.intersection(item):
            require(strings(item[probe]), f"{name} needs a {probe} argument array")
        require(isinstance(item["adapters"], list) and (item["adapters"] or probes.intersection(item)),
                f"{name} needs adapters")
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
    missing_reads = set(reads) - {item["name"] for item in config["candidates"] if "controlledReads" in item}
    require(not missing_reads, f"missing required controlled reads for {sorted(missing_reads)}")
    for key, names in requirements.items():
        probe = PROBES[key]
        absent = set(names) - {item["name"] for item in config["candidates"] if probe.key in item}
        require(not absent, f"missing required {probe.label} for {sorted(absent)}")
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


def scripted(mode, command, check, **kwargs):
    row = dict(mode=mode, status="untested", passedSchedules=0)
    if command is None:
        return row
    row["command"] = command
    try:
        count = check(command, **kwargs)
        require(count > 0, "empty schedule")
        row.update(status="passed", passedSchedules=count)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        row.update(status="failed", error=str(exc))
    return row


def digest(data):
    return hashlib.sha256(data).hexdigest()


def server_config(config, names):
    # Validate the original manifest too. A mixed adapter may legitimately
    # serve both roles. Only its server profiles belong in this run.
    plans(config, (), ())
    selected = []
    for item in config["candidates"]:
        if item["name"] not in names:
            continue
        server = {k: item[k] for k in ("name", "requestBody", "serverHandoff") if k in item}
        server["adapters"] = []
        for adapter in item["adapters"]:
            profiles = [p for p in adapter["profiles"] if p not in run.CLIENTS]
            if profiles:
                server["adapters"].append(dict(adapter, profiles=profiles))
        selected.append(server)
    missing = set(names) - {item["name"] for item in selected}
    require(not missing, f"missing required servers {sorted(missing)}")
    return dict(version=1, candidates=selected)


def report(manifest, vectors, required, full=(), reads=(), servers=(), **requirements):
    config = json.loads(manifest, object_pairs_hook=unique)
    if servers:
        require(not (required or full or reads or any(requirements.values())),
                "--servers-only cannot be combined with --require options")
        config = server_config(config, servers)
        required = [p for p in run.PROFILES if p not in run.CLIENTS]
        requirements = dict(server_switches=servers, request_bodies=servers)
    candidates = plans(config, required, full, reads, **requirements)
    spec = json.loads(vectors, object_pairs_hook=unique)
    require(spec["version"] == 1, "unsupported vector version")
    ids = [c["id"] for c in spec["cases"]]
    require(strings(ids) and len(set(ids)) == len(ids) and all("." in name for name in ids)
            and {name.split(".", 1)[0] for name in ids} == set(run.PROFILES),
            "each profile needs uniquely named cases")
    results = {name: replay(plan, spec["cases"]) for name, plan in candidates.items()}
    rows = [row for candidate in results.values() for row in candidate]
    controlled = {}
    observations = {key: {} for key in PROBES}
    for item in config["candidates"]:
        controlled[item["name"]] = [
            scripted(mode, item.get("controlledReads"), window.check, terminal=mode == "endings", source=spec["cases"])
            for mode in ("widths", "endings")]
        for key, probe in PROBES.items():
            observations[key][item["name"]] = scripted(probe.key, item.get(probe.key), probe.module.check)
    summaries = {}
    for key, probe in PROBES.items():
        observed = observations[key]
        summaries[probe.key + "Sha256"] = digest(Path(probe.module.__file__).read_bytes())
        summaries[f"require{probe.title}For"] = sorted(set(requirements.get(key, ())))
        summaries[probe.plural] = observed
        summaries[f"passed{probe.title}Schedules"] = sum(row["passedSchedules"] for row in observed.values())
        for status in ("failed", "untested"):
            summaries[status + probe.totals] = sum(row["status"] == status for row in observed.values())
    modes = [mode for candidate in controlled.values() for mode in candidate]
    return dict(version=1, manifestSha256=digest(manifest), vectorsSha256=digest(vectors),
                shutdownSha256=digest(Path(run.__file__).with_name("shutdown.py").read_bytes()),
                observerSha256=digest(Path(run.__file__).read_bytes()), suiteSha256=digest(Path(__file__).read_bytes()),
                **summaries,
                windowSha256=digest(Path(window.__file__).read_bytes()),
                upgradeFieldsSha256=digest(Path(upgrade_fields.__file__).read_bytes()),
                requireReadsFor=sorted(set(reads)), controlledReads=controlled,
                passedReadSchedules=sum(mode["passedSchedules"] for mode in modes),
                failedReadModes=sum(mode["status"] == "failed" for mode in modes),
                untestedReadModes=sum(mode["status"] == "untested" for mode in modes),
                required=sorted(set(required)), requireAllFor=sorted(set(full)), candidates=results,
                passedSchedules=sum(row["passedSchedules"] for row in rows),
                failedProfiles=sum(row["status"] == "failed" for row in rows),
                untestedProfiles=sum(row["status"] == "untested" for row in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--servers-only", nargs="+", metavar="NAME", default=[],
                        help="require all server profiles, request input and handoff for each named server")
    parser.add_argument("--require", choices=run.PROFILES, action="append", default=[])
    parser.add_argument("--require-all-for", metavar="NAME", action="append", default=[],
                        help="require this named candidate and every profile on it")
    parser.add_argument("--require-reads-for", metavar="NAME", action="append", default=[],
                        help="require this named candidate and both controlled read modes")
    for key, probe in PROBES.items():
        parser.add_argument("--require-" + probe.label.replace(" ", "-") + "-for",
                            dest=key, metavar="NAME", action="append", default=[],
                            help=f"require this candidate and its {probe.label} adapter")
    args = parser.parse_args()
    try:
        result = report(args.manifest.read_bytes(), run.CASES.read_bytes(), args.require,
                        args.require_all_for, args.require_reads_for, servers=args.servers_only,
                        **{key: getattr(args, key) for key in PROBES})
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    for name, rows in result["candidates"].items():
        print(name, *(f"{r['profile']}={r['status']}({r['passedSchedules']})" for r in rows), file=sys.stderr)
        for row in rows:
            if row["status"] == "failed":
                print(name, row["profile"], row.get("error") or row["results"][-1], file=sys.stderr)
        modes = [*result["controlledReads"][name], *(result[p.plural][name] for p in PROBES.values())]
        print(name, *(f"{r['mode']}={r['status']}({r['passedSchedules']})" for r in modes), file=sys.stderr)
        for mode in modes:
            if mode["status"] == "failed":
                print(name, mode["mode"], mode["error"], file=sys.stderr)
    return int(bool(result["failedProfiles"] or result["failedReadModes"]
                    or any(result["failed" + p.totals] for p in PROBES.values())))


if __name__ == "__main__":
    sys.exit(main())
