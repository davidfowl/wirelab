"""Replay the RC12 Azure resource observations without launching a server."""
import gzip
import json
from hashlib import sha256
from pathlib import Path

from bench.soak import run
from bench.soak.origin import attempts, proxied, resources, trial
from evidence.server_build.b9923a21.resources import replay
from evidence.server_build.d51511ae.rollout.run import RC12
from scripts.azure.recovery import select

CONTROLLER = "0cc6dc3365875db52e636f2a6ec1256f8db4732f"
HERE = Path(__file__).resolve().parent


def inputs(folder, workload, observer_exit, guest_exit=0):
    target, _, nginx = select(RC12)
    machine = (folder / "machine.txt").read_text().splitlines()
    index = machine.index("workload=" + workload)
    hashes = [line.split()[0] for line in machine[index + 2:-1]]
    if ((folder / "receipt").read_text().split() != ["recovery", CONTROLLER, RC12, str(guest_exit)]
            or (folder / "exit.txt").read_text().strip() != str(observer_exit)
            or machine[:2] != ["azure-recovery", CONTROLLER] or machine[index + 1] != RC12
            or hashes[:2] != [nginx, target.digest] or machine[-1] != "0-3"):
        raise ValueError("different controller, origin, workload or exit")
    files = {Path(path).name: digest for path, digest in target.record["files"].items()}
    expected = dict(server="C#", nginx=nginx, template=sha256(proxied.TEMPLATE.read_bytes()).hexdigest(),
                    app={key: files[key] for key in ("Http11.dll", "Probe.dll")},
                    candidate=dict(target.record, archive_sha256=target.digest, root="left"))
    return expected, hashes[2:]


def steady(folder, rate):
    expected, hashes = inputs(folder, folder.name, 3)
    plan = folder / "plan.json"
    settings, _ = trial.read_plan(plan)
    if (not trial.sampled_rss(settings) or settings["rate"] != rate
            or hashes != [settings["counter_sha256"]]):
        raise ValueError("different resource policy, rate or allocation reader")
    traffic = folder / "traffic.jsonl.gz"
    score = trial.score(plan, traffic, folder / "samples.jsonl", candidate_inputs=expected)
    if score != json.loads((folder / "score.json").read_bytes()) or trial.status(score) != 3:
        raise ValueError("local score changed or failed")
    with gzip.open(traffic) as stream:
        batch, summary = map(json.loads, stream)
    offers = batch["offers"]
    if attempts.check_log(summary["attempt_log"], summary["origin_port"], offers) != summary["proxy"]:
        raise ValueError("different nginx attempt log")
    cost = score["application"]["allocation"]
    overhead = (cost["allocated_bytes"] - cost["payload_bytes"]) / cost["checked"] / 1024
    print(f"{rate}/s: {cost['checked']}/{offers['scheduled']} checked, {offers['refused']} refused, "
          f"{overhead:.2f} KiB overhead per checked reply, "
          f"{score['max_rollup_kib'] / 1024:.2f} MiB sampled RSS, "
          f"{score['peak_bytes'] / 2**20:.2f} MiB group peak")


def waiter(folder):
    expected, hashes = inputs(folder, "waiter", 0)
    row = json.loads((folder / "waiter.json").read_bytes())
    trial.check_candidate(row, expected)
    replay.waiter.validate(row)
    if hashes or row["passed"] is not True or row["deadline_met"] is not True:
        raise ValueError("waiter failed")
    print(f"Waiter: {row['dial_to_get_ns'] / 1e6:.2f} ms from dial")


def recovery(folder):
    expected, hashes = inputs(folder, "recovery", 1, guest_exit=1)
    with gzip.open(folder / "waves.json.gz") as stream:
        row = json.load(stream)
    trial.check_candidate(row, expected)
    if (hashes or row["error"] != "ReportedPeakDecrease" or row["passed"] is not False
            or row["drained"] is not True or row["checked_after"] is not True):
        raise ValueError("different recovery result")
    try:
        replay.REPEAT.validate(row, isolated=True)
    except resources.ReportedPeakDecrease:
        pass
    else:
        raise ValueError("strict replay accepted the reported peak decrease")

    # Keep the original rejection. Check the raw quiet observations separately
    # because the strict validator exits before it compares the two halves.
    limits, waves = row["limits"], row["waves"]
    drops = [(i + 1, resources.hwm_drop(sample, limits[i - 1]))
             for i, sample in enumerate(limits) if i and sample["hwm_kib"] < limits[i - 1]["hwm_kib"]]
    if len(limits) != 22 or len(waves) != 20 or drops != [(9, 84)]:
        raise ValueError("different observation schedule or peak change")
    replay.REPEAT.validate_cadence(row, waves, True)
    for wave in waves:
        replay.REPEAT.check.validate_wave(wave, waves[0]["samples"][0]["sockets"])
    before, after = (max(w["quiet_kib"] for w in part) for part in (waves[:10], waves[10:]))
    if (before, after) != (139472, 159688) or after <= before * run.GROWTH:
        raise ValueError("quiet RSS miss did not reproduce")
    worst = max(w["recovery_ns"] for w in waves)
    print(f"Recovery rejected: VmHWM fell 84 KiB at reading 9. "
          f"Quiet RSS grew {(after / before - 1):.2%}. Slowest recovery {worst / 1e6:.2f} ms.")


if __name__ == "__main__":
    steady(HERE / "half", 100)
    steady(HERE / "mixed", 200)
    waiter(HERE / "waiter")
    recovery(HERE / "recovery")
