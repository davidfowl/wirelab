"""Replay trusted HTTP/1.1 adapters and emit a JSON coverage report on stdout."""
import argparse
from contextlib import closing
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
import handoff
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


def plans(config, required, full, reads=(), switches=(), server_switches=(), downloads=(), sources=(), request_bodies=(), pipelines=(), pipeline_switches=()):
    require(isinstance(config, dict) and set(config) == {"version", "candidates"}
            and config["version"] == 1 and isinstance(config["candidates"], list)
            and config["candidates"], "expected a version 1 manifest with candidates")
    groups_by_name = {}
    for item in config["candidates"]:
        probes = {"pipelineHandoff", "pipeline", "requestBody", "source", "download", "controlledReads", "handoff", "serverHandoff"}
        require(isinstance(item, dict) and {"name", "adapters"} <= set(item) <= {"name", "adapters"} | probes,
                "expected name, adapters and optional pipelineHandoff, pipeline, requestBody, source, download, controlledReads, handoff or serverHandoff")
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
    missing_switches = set(switches) - {item["name"] for item in config["candidates"] if "handoff" in item}
    require(not missing_switches, f"missing required handoff for {sorted(missing_switches)}")
    missing_servers = set(server_switches) - {item["name"] for item in config["candidates"] if "serverHandoff" in item}
    require(not missing_servers, f"missing required server handoff for {sorted(missing_servers)}")
    missing_downloads = set(downloads) - {item["name"] for item in config["candidates"] if "download" in item}
    require(not missing_downloads, f"missing required download for {sorted(missing_downloads)}")
    missing_sources = set(sources) - {item["name"] for item in config["candidates"] if "source" in item}
    require(not missing_sources, f"missing required source for {sorted(missing_sources)}")
    missing_pipeline_switches = set(pipeline_switches) - {item["name"] for item in config["candidates"] if "pipelineHandoff" in item}
    require(not missing_pipeline_switches, f"missing required pipeline handoff for {sorted(missing_pipeline_switches)}")
    missing_pipelines = set(pipelines) - {item["name"] for item in config["candidates"] if "pipeline" in item}
    require(not missing_pipelines, f"missing required pipeline for {sorted(missing_pipelines)}")
    missing_bodies = set(request_bodies) - {item["name"] for item in config["candidates"] if "requestBody" in item}
    require(not missing_bodies, f"missing required request body for {sorted(missing_bodies)}")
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


def report(manifest, vectors, required, full=(), reads=(), switches=(), server_switches=(), downloads=(), sources=(), request_bodies=(), pipelines=(), pipeline_switches=()):
    config = json.loads(manifest, object_pairs_hook=unique)
    candidates = plans(config, required, full, reads, switches, server_switches, downloads, sources, request_bodies, pipelines, pipeline_switches)
    spec = json.loads(vectors, object_pairs_hook=unique)
    require(spec["version"] == 1, "unsupported vector version")
    ids = [c["id"] for c in spec["cases"]]
    require(strings(ids) and len(set(ids)) == len(ids) and all("." in name for name in ids)
            and {name.split(".", 1)[0] for name in ids} == set(run.PROFILES),
            "each profile needs uniquely named cases")
    results = {name: replay(plan, spec["cases"]) for name, plan in candidates.items()}
    rows = [row for candidate in results.values() for row in candidate]
    controlled, handoffs, servers, streams, uploads = {}, {}, {}, {}, {}
    batches, transitions = {}, {}
    bodies = {}
    for item in config["candidates"]:
        controlled[item["name"]] = [
            scripted(mode, item.get("controlledReads"), window.check, terminal=mode == "endings", source=spec["cases"])
            for mode in ("widths", "endings")]
        transitions[item["name"]] = scripted("pipelineHandoff", item.get("pipelineHandoff"), pipeline_handoff.check)
        batches[item["name"]] = scripted("pipeline", item.get("pipeline"), pipeline.check)
        bodies[item["name"]] = scripted("requestBody", item.get("requestBody"), request_body.check)
        uploads[item["name"]] = scripted("source", item.get("source"), source.check)
        streams[item["name"]] = scripted("download", item.get("download"), download.check)
        handoffs[item["name"]] = scripted("handoff", item.get("handoff"), handoff.check)
        servers[item["name"]] = scripted("serverHandoff", item.get("serverHandoff"), server_handoff.check)
    modes = [mode for candidate in controlled.values() for mode in candidate]
    return dict(version=1, manifestSha256=digest(manifest), vectorsSha256=digest(vectors),
                shutdownSha256=digest(Path(run.__file__).with_name("shutdown.py").read_bytes()),
                observerSha256=digest(Path(run.__file__).read_bytes()), suiteSha256=digest(Path(__file__).read_bytes()),
                pipelineHandoffSha256=digest(Path(pipeline_handoff.__file__).read_bytes()),
                requirePipelineHandoffFor=sorted(set(pipeline_switches)), pipelineHandoffs=transitions,
                passedPipelineHandoffSchedules=sum(row["passedSchedules"] for row in transitions.values()),
                failedPipelineHandoffs=sum(row["status"] == "failed" for row in transitions.values()),
                untestedPipelineHandoffs=sum(row["status"] == "untested" for row in transitions.values()),
                pipelineSha256=digest(Path(pipeline.__file__).read_bytes()),
                requirePipelineFor=sorted(set(pipelines)), pipelines=batches,
                passedPipelineSchedules=sum(row["passedSchedules"] for row in batches.values()),
                failedPipelines=sum(row["status"] == "failed" for row in batches.values()),
                untestedPipelines=sum(row["status"] == "untested" for row in batches.values()),
                requestBodySha256=digest(Path(request_body.__file__).read_bytes()),
                requireRequestBodyFor=sorted(set(request_bodies)), requestBodies=bodies,
                passedRequestBodySchedules=sum(row["passedSchedules"] for row in bodies.values()),
                failedRequestBodies=sum(row["status"] == "failed" for row in bodies.values()),
                untestedRequestBodies=sum(row["status"] == "untested" for row in bodies.values()),
                sourceSha256=digest(Path(source.__file__).read_bytes()),
                requireSourceFor=sorted(set(sources)), sources=uploads,
                passedSourceSchedules=sum(row["passedSchedules"] for row in uploads.values()),
                failedSources=sum(row["status"] == "failed" for row in uploads.values()),
                untestedSources=sum(row["status"] == "untested" for row in uploads.values()),
                downloadSha256=digest(Path(download.__file__).read_bytes()),
                requireDownloadFor=sorted(set(downloads)), downloads=streams,
                passedDownloadSchedules=sum(row["passedSchedules"] for row in streams.values()),
                failedDownloads=sum(row["status"] == "failed" for row in streams.values()),
                untestedDownloads=sum(row["status"] == "untested" for row in streams.values()),
                windowSha256=digest(Path(window.__file__).read_bytes()),
                upgradeFieldsSha256=digest(Path(upgrade_fields.__file__).read_bytes()),
                serverHandoffSha256=digest(Path(server_handoff.__file__).read_bytes()),
                requireServerHandoffFor=sorted(set(server_switches)), serverHandoffs=servers,
                passedServerHandoffSchedules=sum(row["passedSchedules"] for row in servers.values()),
                failedServerHandoffs=sum(row["status"] == "failed" for row in servers.values()),
                untestedServerHandoffs=sum(row["status"] == "untested" for row in servers.values()),
                handoffSha256=digest(Path(handoff.__file__).read_bytes()),
                requireHandoffFor=sorted(set(switches)), handoffs=handoffs,
                passedHandoffSchedules=sum(row["passedSchedules"] for row in handoffs.values()),
                failedHandoffs=sum(row["status"] == "failed" for row in handoffs.values()),
                untestedHandoffs=sum(row["status"] == "untested" for row in handoffs.values()),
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
    parser.add_argument("--require", choices=run.PROFILES, action="append", default=[])
    parser.add_argument("--require-all-for", metavar="NAME", action="append", default=[],
                        help="require this named candidate and every profile on it")
    parser.add_argument("--require-reads-for", metavar="NAME", action="append", default=[],
                        help="require this named candidate and both controlled read modes")
    parser.add_argument("--require-server-handoff-for", metavar="NAME", action="append", default=[],
                        help="require this named candidate and its server handoff adapter")
    parser.add_argument("--require-pipeline-handoff-for", metavar="NAME", action="append", default=[],
                        help="require this client's pipeline handoff adapter")
    parser.add_argument("--require-pipeline-for", metavar="NAME", action="append", default=[],
                        help="require this client's pipeline adapter")
    parser.add_argument("--require-request-body-for", metavar="NAME", action="append", default=[],
                        help="require this server's streaming request reader")
    parser.add_argument("--require-source-for", metavar="NAME", action="append", default=[],
                        help="require this candidate and its loopback upload source adapter")
    parser.add_argument("--require-download-for", metavar="NAME", action="append", default=[],
                        help="require this named candidate and its streaming download adapter")
    parser.add_argument("--require-handoff-for", metavar="NAME", action="append", default=[],
                        help="require this named candidate and its client handoff adapter")
    args = parser.parse_args()
    try:
        result = report(args.manifest.read_bytes(), run.CASES.read_bytes(), args.require,
                        args.require_all_for, args.require_reads_for, args.require_handoff_for,
                        args.require_server_handoff_for, args.require_download_for, args.require_source_for, args.require_request_body_for, args.require_pipeline_for,
                        args.require_pipeline_handoff_for)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    for name, rows in result["candidates"].items():
        print(name, *(f"{r['profile']}={r['status']}({r['passedSchedules']})" for r in rows), file=sys.stderr)
        for row in rows:
            if row["status"] == "failed":
                print(name, row["profile"], row.get("error") or row["results"][-1], file=sys.stderr)
        modes = [*result["controlledReads"][name], result["handoffs"][name], result["serverHandoffs"][name],
                 result["downloads"][name], result["sources"][name], result["requestBodies"][name], result["pipelines"][name],
                 result["pipelineHandoffs"][name]]
        print(name, *(f"{r['mode']}={r['status']}({r['passedSchedules']})" for r in modes), file=sys.stderr)
        for mode in modes:
            if mode["status"] == "failed":
                print(name, mode["mode"], mode["error"], file=sys.stderr)
    return int(any(result[key] for key in ("failedProfiles", "failedReadModes", "failedHandoffs",
                                           "failedServerHandoffs", "failedDownloads", "failedSources", "failedRequestBodies", "failedPipelines",
                                           "failedPipelineHandoffs")))


if __name__ == "__main__":
    sys.exit(main())
