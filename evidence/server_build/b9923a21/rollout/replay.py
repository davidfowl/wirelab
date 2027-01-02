"""Recheck the 720-second rehearsal from recorded offers, nginx attempts and milestones."""
from contextlib import redirect_stdout
import gzip
from hashlib import sha256
from importlib import import_module
from io import StringIO
import json
from pathlib import Path

from bench.rollout.receipts.replay import require
from bench.soak.origin import admission, capacity, demand, outcomes, proxied
from bench.soak.run import BUDGET
from . import run

HERE = Path(__file__).parent


def check_traffic(report, traffic, fallback):
    offers = traffic["offers"]
    require(offers["period"] == 0 and offers["seconds"] == run.SECONDS and
            offers["rate"] == demand.TARGET, "wrong clock")
    switches = report["switches"]
    scored = dict(switches=[dict(step) for step in switches], issues=[], windows=[])
    # Erase the recorded overlap counts before deriving them from the original finish times.
    for step in scored["switches"]:
        step.pop("steady_replies")
    run.driver.score(offers, scored)
    for key, value in scored.items():
        require(report[key] == value, f"different {key}")
    attempts = run.driver.account(traffic["log"], traffic["ports"], traffic["workers"], offers, switches)
    require(report["attempts"] == attempts, "different routing totals")
    if fallback != run.RC6:
        run.check_outcomes(report)
        return
    totals = outcomes.validate("C#", report["outcomes"])
    queries = demand.count(switches[1], "credit_queries")
    require(queries >= 2 and totals["Completed"] == attempts[1] + queries == sum(totals.values()),
            "candidate exchange count")


def check(report, traffic, trace, status, *, fallback=run.RC6):
    check_pair(report, traffic, trace, status, run.targets(fallback))


def check_pair(report, traffic, trace, status, pair):
    """The caller selects two reviewed archives independently of the report."""
    run.schedule(report)
    run.measurements(report)
    _check_payload(report, traffic, trace, pair)
    if report["issues"]:
        require(status == 1 and report.get("failure") == "ValueError", "missing traffic failure")
    else:
        require(status == 0 and "failure" not in report, "unexpected failure")


def check_payload(report, traffic, trace, fallback):
    """Check the application, traffic and trace independently of the capture exit code."""
    _check_payload(report, traffic, trace, run.targets(fallback))


def _check_payload(report, traffic, trace, pair):
    fallback, candidate = (target.record["revision"] for target in pair)
    require(report["drained"] is True and report["checked_after"] is True and
            report["final_free"] == BUDGET, "final drain or credit")
    require(report["builds"] == [target.identity() for target in pair], "wrong applications")
    require(report["template"] == sha256(run.driver.template().encode()).hexdigest(), "wrong proxy template")
    for version in (fallback, candidate):
        inputs = (run.driver.BASE / version[:8] / "interop/SHA256SUMS").read_text().splitlines()
        require(f'{report["nginx"]}  peers/nginx/objs/nginx' in inputs, "wrong nginx")
    require(sha256(traffic).hexdigest() == report["traffic_sha256"], "changed offer record")
    check_traffic(report, json.loads(traffic), fallback)
    text = StringIO()
    with redirect_stdout(text):
        run.driver.trace(report["switches"])
    require(text.getvalue() == trace, "different retirement trace")


def check_restart(folder, report):
    restart = import_module("evidence.server_build.97696b55.restart.check")
    refusals = import_module("evidence.server_build.97696b55.outcomes.refusals")
    writer = run.targets()[1]
    candidate = dict(writer.record, archive_sha256=writer.digest, root="left")
    expected = dict(server="C#", candidate=candidate, nginx=report["nginx"],
                    app={Path(k).name: v for k, v in writer.record["files"].items() if k.endswith(".dll")},
                    template=sha256(proxied.TEMPLATE.read_bytes()).hexdigest())
    text = restart.check(json.loads((folder / "restart.json").read_bytes()), expected)
    require(text == (folder / "restart.trace").read_text(), "different restart trace")
    result = json.loads((folder / "refusals.json").read_bytes())
    require(result["candidate"] == candidate and result["nginx"] == report["nginx"]
            and result["checked_after"] is True and result["passed"] is True, "different refusal inputs")
    local, upstream = result["local"], result["upstream"]
    for row, template in ((local, capacity.TEMPLATE), (upstream, admission.TEMPLATE)):
        outcomes.validate("C#", row["outcomes"])
        require(row["drained"] is True and row["free"][-1] == BUDGET and
                row["template"] == sha256(template.read_bytes()).hexdigest(), "refusal recovery")
    require(local["checked"] == capacity.LIMIT and local["gets"] == [503, 200] and
            local["refusal"] == "GET /echo?busy REJECTED - - 503", "local refusal")
    require(upstream["holders"] * upstream["reserved_each"] == BUDGET and
            upstream["busy"] == [100, 503] and upstream["fresh"] == [100, 200], "upstream refusal")
    admission.check_attempts(upstream["proxy"])
    refusals.counts(local, capacity.LIMIT + 1 + local["credit_gets"], 0)
    refusals.counts(upstream, upstream["holders"] + 1 + len(upstream["free"]), 1)


def replay(folder, fallback, observer, job):
    report = json.loads((folder / "report.json").read_bytes())
    machine = (folder / "machine.txt").read_text().splitlines()
    label = "rollout" if fallback == run.RC6 else "rollout-counted"
    require(machine[:7] == [label, f"{observer} {job} 1", f"{observer} Linux X64",
                            fallback, run.RC10, run.PROBE, run.targets(fallback)[1].record["harness"]] and
            machine[-3:] == [report["nginx"], *[b["archive"] for b in report["builds"]]], "different host inputs")
    traffic = gzip.decompress((folder / "traffic.json.gz").read_bytes())
    check(report, traffic, (folder / "switches.trace").read_text(), int((folder / "exit.txt").read_text()),
          fallback=fallback)
    if fallback == run.RC6:
        check_restart(folder, report)
    else:
        print("completed by process including direct probes", [row["Completed"] for row in report["outcomes"]])
    print(fallback[:8], sum(window["checked"] for window in report["windows"]), "steady replies checked")
    print("upstream attempts by generation including probes", report["attempts"])
    print("recorded traffic misses", report["issues"])


if __name__ == "__main__":
    replay(HERE, run.RC6, "be35bbfd5ecd5ed027f734e1ef86b11a3f5a7be6", 53009744499)
    replay(HERE / "counted", run.RC9, "5df8c60e94390a63bf6a426bfd4a5e18781da6bb", 53021348450)
