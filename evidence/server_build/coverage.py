"""Validate one --servers-only report against the kit used for that build."""
from hashlib import sha256
import json
from pathlib import Path

INPUTS = {"manifestSha256": "project.json", "vectorsSha256": "cases.json",
          "suiteSha256": "suite.py", "observerSha256": "run.py",
          "requestBodySha256": "request_body.py", "serverHandoffSha256": "server_handoff.py",
          "shutdownSha256": "shutdown.py"}
PROFILES = {"server": 297, "storage": 28, "stream": 11, "admission": 4, "pressure": 10, "shutdown": 24}
PROBES = {"requestBodies": ("requestBody", "--request-body", 48),
          "serverHandoffs": ("serverHandoff", "--server-handoff", 3486)}
# Pin the distribution too. A missed cut cannot be made up on another case.
MULTIPLE = {"server.request-line": 237, "server.chunk-trailer-reuse": 51, "server.fixed-binary-reuse": 9,
            "storage.echo-boundary": 28, "pressure.progress": 10}

# Require both the manifest and the reported command to select these build outputs.
# Otherwise a changed manifest could silently test a different binary.
ADAPTERS = {
    ".NET 11": (["dotnet", "examples/csharp/bin/Release/net11.0/Example.dll"],
                ["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll"],
                ["dotnet", "comparison/boundary/csharp/bin/Release/net11.0/Store.dll"], 128),
    "Blood": (["examples/blood/hello"], ["tests/library/blood/checks"],
              ["comparison/boundary/blood/store", "{port}", "8", "8"], 8),
    "Native Rattle": (["src/rattle/bazel-bin/hello"], ["src/rattle/bazel-bin/handler_checks"],
                      ["src/rattle/bazel-bin/store", "{port}", "8", "8"], 8),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def validate(root: Path, report: dict, name: str) -> dict:
    require(name in ADAPTERS, "unknown server")
    kit = root / "conformance"
    data = {file: (kit / file).read_bytes() for file in INPUTS.values()}
    for key, file in INPUTS.items():
        require(sha256(data[file]).hexdigest() == report.get(key), f"unexpected {file}")
    # The handoff observer imports this helper. Verify its report digest while
    # preserving the seven input keys of the historical .NET build record.
    require(sha256((kit / "upgrade_fields.py").read_bytes()).hexdigest() == report.get("upgradeFieldsSha256"),
            "unexpected upgrade_fields.py")
    manifest = json.loads(data["project.json"])
    candidate, = [c for c in manifest["candidates"] if c["name"] == name]
    cases = json.loads(data["cases.json"])["cases"]
    ids = [case["id"] for case in cases]
    require(len(set(ids)) == len(ids), "duplicate case")
    require(list(report.get("candidates", {})) == [name] and report.get("required") == sorted(PROFILES),
            "wrong server selection")
    require(report.get("failedProfiles") == 0 and report.get("passedSchedules") == sum(PROFILES.values()),
            "incomplete server run")

    hello, checks, store, slots = ADAPTERS[name]
    commands = dict(server=hello, storage=hello, stream=checks, admission=checks,
                    pressure=store, shutdown=[*checks, "--shutdown"])
    counts = {}
    for row in report["candidates"][name]:
        profile = row["profile"]
        if profile not in PROFILES:
            require(row.get("status") == "untested", f"unexpected profile {profile}")
            continue
        adapter, = [a for a in candidate["adapters"] if profile in a["profiles"]]
        require(row.get("command") == adapter["command"] == commands[profile]
                and row.get("port") == adapter.get("port", 0) == 0, f"wrong {profile} binary")
        require(row.get("slots") == adapter.get("slots") == (slots if profile == "pressure" else None),
                f"wrong {profile} slots")
        expected = PROFILES[profile]
        require(profile not in counts and row.get("status") == "passed" and row.get("untested") == []
                and row.get("passedSchedules") == expected and "error" not in row, f"incomplete {profile}")
        results = row.get("results", [])
        require([r.get("id") for r in results] == [case for case in ids if case.startswith(profile + ".")]
                and all(r.get("passed") is True and "error" not in r and type(r.get("schedules")) is int
                        and r["schedules"] == MULTIPLE.get(r["id"], 1) for r in results)
                and sum(r["schedules"] for r in results) == expected, f"missing {profile} cases")
        counts[profile] = expected
    require(counts.keys() == PROFILES.keys(), "missing server profile")
    for key, (mode, flag, count) in PROBES.items():
        rows = report.get(key, {})
        probe = rows.get(name, {})
        title = mode[0].upper() + mode[1:]
        require(list(rows) == [name] and probe.get("mode") == mode
                and probe.get("command") == candidate.get(mode) == [*checks, flag]
                and probe.get("status") == "passed" and "error" not in probe
                and probe.get("passedSchedules") == report.get(f"passed{title}Schedules") == count
                and report.get(f"require{title}For") == [name]
                and report.get("failed" + key[0].upper() + key[1:]) == 0, f"incomplete {key}")
        counts[key] = count
    return {"schedules": counts, "inputs": {file: report[k] for k, file in INPUTS.items()}}
