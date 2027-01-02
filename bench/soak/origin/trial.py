"""Match saved traffic and CPU intervals to a plan chosen before either capture."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from .. import run
from . import clock, demand, replay

RC12 = "d51511ae8699eb29d245fb567d4023be4c765568"
RC12_RSS = "rc12-sampled-rss-v1"


def sampled_rss(plan):
    """Only a predeclared, digest-bound RC12 local plan can change the VmHWM check."""
    if "rss_policy" not in plan:
        return False
    if (plan["rss_policy"] != RC12_RSS or plan.get("local_resources") is not True
            or plan["server"] != "C#" or not isinstance(plan.get("candidate"), dict)
            or plan["candidate"].get("revision") != RC12
            or "control_archive" in plan):
        raise ValueError("unexpected RSS policy")
    return True


def read_plan(path):
    data = path.read_bytes()
    plan = json.loads(data)
    if type(plan.get("collect_outcomes", False)) is not bool:
        raise ValueError("collect_outcomes must be boolean")
    rates = (demand.TARGET // 2, demand.TARGET)
    if "stress" in plan:
        if plan["stress"] is not True or plan.get("split_driver") is not True or not plan.get("candidate"):
            raise ValueError("stress requires a separate driver and an archived candidate")
        rates = (demand.STRESS,)
    if (plan["server"] not in run.SERVERS or demand.count(plan, "rate") not in rates
            or not demand.count(plan, "driver_start_ns") or not demand.count(plan, "origin_start_ns")
            or demand.count(plan, "uncertainty_ns") >= demand.SECONDS * replay.SECOND // 2):
        raise ValueError("invalid trial schedule")
    clock.check(plan)
    sampled_rss(plan)
    if "local_resources" in plan:
        if (plan["local_resources"] is not True or plan["server"] != "C#" or not plan.get("candidate")
                or not plan.get("split_driver") or "stress" in plan or not plan.get("counter_sha256")):
            raise ValueError("expected a C# resource observation")
        exchange = plan["clock_exchange"]
        if not exchange["send_ns"] <= exchange["stamp_ns"] <= exchange["receive_ns"]:
            raise ValueError("inconsistent local clock exchange")
    names = {"Probe.dll", "Http11.dll"} if plan["server"] == "C#" else {"soak"}
    if (not isinstance(plan["app"], dict) or set(plan["app"]) != names or
            any(not re.fullmatch("[0-9a-f]{64}", digest)
                for digest in (plan["nginx"], plan["template"], *plan["app"].values()))):
        raise ValueError("invalid application or proxy hashes")
    return plan, sha256(data).hexdigest()


def check_candidate(plan, expected):
    """Only the archive reader supplies an independent set of candidate inputs."""
    if expected is None:
        if "candidate" in plan:
            raise ValueError("use the release archive reader for a candidate plan")
    elif not expected.get("candidate") or any(plan.get(k) != v for k, v in expected.items()):
        raise ValueError("plan differs from the selected candidate")
    elif plan.get("collect_outcomes") or "outcomes" in plan:
        candidate = expected["candidate"]
        if candidate.get("outcome_args") != [*candidate["route_args"], "--outcomes"]:
            raise ValueError("candidate did not verify outcome collection")


def score(plan_path, traffic_path, samples_path, *, candidate_inputs=None):
    from . import continuous, resources

    plan, digest = read_plan(plan_path)
    check_candidate(plan, candidate_inputs)
    split = candidate_inputs is not None and plan.get("split_driver")
    traffic = continuous.score(traffic_path, plan["rate"], start_ns=plan["driver_start_ns"],
                               split_plan=plan if split else None, stress=plan.get("stress", False))
    check_candidate(traffic, candidate_inputs)
    if plan.get("collect_outcomes", False) != ("outcomes" in traffic):
        raise ValueError("origin outcomes differ from the plan")
    if (traffic.get("plan_sha256") != digest or
            any(traffic.get(k) != plan[k] for k in ("server", "nginx", "template", "app"))):
        raise ValueError("traffic differs from the plan")
    sampled = sampled_rss(plan)
    cpu = resources.replay(samples_path, plan["server"], plan["origin_start_ns"],
                           plan["uncertainty_ns"], plan_sha256=digest, exchange=plan.get("clock_exchange"),
                           sampled_rss=sampled)
    origin = traffic.get("origin_identity")
    if (not isinstance(origin, dict) or origin != cpu["origin_identity"]
            or any(type(v) is not int for v in origin.values())):
        raise ValueError("different origin process or cgroup")
    if not traffic.get("listener") or traffic["listener"] != cpu.get("listener"):
        raise ValueError("missing or different upstream listener in CPU samples")
    if candidate_inputs is not None:
        receipt = traffic["opening"]
        if receipt["sample"] != cpu["opening"]:
            raise ValueError("candidate capture and observer opening differ")
        deadline = plan["origin_start_ns"]
        if plan.get("split_driver"):
            from .split.receipt import check
            check(plan, receipt)
            deadline -= plan["uncertainty_ns"]
        elif "driver_accepted_ns" in receipt or deadline != plan["driver_start_ns"]:
            raise ValueError("unexpected separate driver")
        resources.check_opening(receipt["sample"], origin, receipt["accepted_ns"], deadline)

    windows = []
    # #496. Traffic labels a window by its opening boundary. The CPU
    # observer labels the same interval by its closing boundary.
    for index, (offers, cost) in enumerate(zip(traffic["windows"], cpu["windows"], strict=True)):
        if (offers["window"] != index or cost["window"] != index + 1
                or offers["rate"] != plan["rate"] or offers["seconds"] != demand.SECONDS):
            raise ValueError("different traffic and CPU intervals")
        windows.append(dict(traffic=offers, cpu=cost))
    result = dict(plan_sha256=digest, server=traffic["server"], origin_identity=origin, listener=traffic["listener"],
                driver_start_ns=traffic["start_ns"], ready_ns=traffic["ready_ns"],
                origin_start_ns=cpu["start_ns"], uncertainty_ns=cpu["uncertainty_ns"],
                windows=windows, steady_offer_issues=traffic["steady_offer_issues"],
                peak_bytes=cpu["peak_bytes"], hwm_kib=cpu["hwm_kib"], rss_limit_kib=cpu["rss_limit_kib"],
                misses=cpu["misses"], uncertain_windows=cpu["uncertain_windows"])
    if candidate_inputs is not None:
        result["candidate"] = traffic["candidate"]
    if plan.get("stress"):
        result["stress"] = True
    if split:
        result["proxy_cost"] = traffic["proxy_cost"]
    if split and plan["server"] == "C#":
        result["application"] = traffic["application"]
        result["misses"].extend(traffic["application"]["misses"])
    if plan.get("local_resources"):
        result["local_resources"] = True
        # CPU windows end at cutoff. Reconcile the additional post-recovery
        # reading with the last timed sample, without extending a CPU window.
        with samples_path.open() as stream:
            last = json.loads(stream.readlines()[-1])
        closing = result["application"]["closing"]
        drop = resources.validate(closing, last, sampled_rss=sampled)
        if sampled:
            result.update(rss_policy=plan["rss_policy"],
                          max_hwm_kib=max(cpu["max_hwm_kib"], closing["hwm_kib"]),
                          max_rollup_kib=max(cpu["max_rollup_kib"], closing["rollup"]["rss_kib"]),
                          hwm_drops_kib=cpu["hwm_drops_kib"] + ([drop] if drop else []))
        result.update(peak_bytes=closing["peak_bytes"], hwm_kib=closing["hwm_kib"])
    if "outcomes" in traffic:
        result["outcomes"] = traffic["outcomes"]
    return result


def status(result):
    if result["steady_offer_issues"] or result["misses"]:
        return 1
    if result["uncertain_windows"]:
        return 2
    # A clean stress observation still cannot stand in for either service tier.
    return 3 if result.get("stress") or result.get("local_resources") else 0


def main():
    from .resources import WrongHost

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("traffic", type=Path)
    parser.add_argument("samples", type=Path)
    args = parser.parse_args()
    try:
        result = score(args.plan, args.traffic, args.samples)
    except WrongHost as error:
        print(json.dumps(dict(rejected=str(error))))
        return 1
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as error:
        print(json.dumps(dict(incomplete=type(error).__name__)))
        return 2
    print(json.dumps(result, indent=2))
    return status(result)


if __name__ == "__main__":
    raise SystemExit(main())
