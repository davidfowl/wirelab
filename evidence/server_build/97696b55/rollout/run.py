"""Run the retained C# applications through one promotion and rollback under load."""
import argparse
import asyncio
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
from tempfile import TemporaryDirectory
from time import monotonic_ns
from unittest.mock import patch

from bench.rollout.canary.trial import free_port
from bench.rollout.receipts.reload.outcome import retired
from bench.rollout.receipts.reload.run import Reload, until
from bench.rollout.receipts.replay import require
from bench.soak import paced, run
from bench.soak.origin import CONNECTIONS, WORKERS, admission, attempts, continuous, demand, proxied, replay
from evidence.server_build import edge

BASE = Path(__file__).resolve().parents[2]
VERSIONS = ("1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7", "97696b5577fd0298012d3521e4e7ba100a55830c")
SECONDS = 3 * demand.SECONDS
MARKS = ("held", "reload", "first", "fresh", "released", "exited", "stopped")


def template():
    # Keep both workers and the shared limit. Add worker identity and exit notices.
    return proxied.TEMPLATE.read_text().replace("error_log stderr crit;", "error_log workers.log notice;").replace(
        "log_format result '", "log_format result '$pid ")


class Proxy(Reload):
    def route(self, generation):
        self.config.write_text(template().replace("EDGE_PORT", str(self.port))
                               .replace("ORIGIN_PORT", str(self.origins[generation])))

    async def reload(self, index, now, step):
        self.route(index + 1)
        step["reload"] = now()
        self.master.send_signal(signal.SIGHUP)
        def switched():
            workers, notices = self.state()
            gone = retired(workers, notices, index, self.width)
            old_workers = workers[index * self.width:(index + 1) * self.width]
            return len(gone) == 1 and all(notices[w] for w in old_workers)

        await until(switched)
        step["first"] = now()
        workers, events = self.state()
        worker, = retired(workers, events, index, self.width)
        step["first_worker"] = workers.index(worker) % self.width


class Fresh(proxied.Traffic):
    async def exchange(self, peer, index, n):
        # Never retry a POST. Include the dial in each request, including during SIGHUP.
        try:
            await super().exchange(peer, index, n)
        finally:
            peer.close()


def start(hosts, command, service_cpus, totals=None, group=None):
    # The worker thread that launches a replacement inherits the driver mask.
    os.sched_setaffinity(0, service_cpus)
    with patch.dict(run.SERVERS, {"C#": command}):
        return hosts.enter_context(admission.origin_process(
            "C#", WORKERS, run.BUDGET, connections=CONNECTIONS, totals=totals, group=group))


async def swap(proxy, index, old, now, step, observe=None, *, change=None, shutdown=None):
    """Hold one POST until the first old worker exits and the replacement serves a GET."""
    upload, fresh = proxied.Peer(proxy.port), proxied.Peer(proxy.port)
    port = proxy.origins[index]

    def reaped():
        return retired(*proxy.state(), index, proxy.width)

    try:
        upload.ordinal = -(2 * index + 1)
        await upload.begin(b"POST /sum", b"Content-Length: 2\r\n")
        upload.writer.write(b"a")
        await upload.writer.drain()
        # Wait for the reservation. Check the POST's worker and port separately in the log.
        step["credit_queries"] = 0
        async with asyncio.timeout(1):
            while True:
                step["credit_queries"] += 1
                if int(await run.ask(port, b"/free")) == run.BUDGET - 2:
                    break
                await asyncio.sleep(.005)
        step["held"] = now()
        if observe:
            observe("held")
        await (change or proxy.reload)(index, now, step)

        fresh.ordinal = upload.ordinal - 1
        await fresh.get(b"/echo?fresh", b"?fresh")
        step["fresh"] = now()
        if observe:
            observe("fresh")
        require(old.poll() is None and len(reaped()) == 1, "outgoing upload lost")
        step["released"] = now()
        upload.writer.write(b"b")
        await upload.writer.drain()
        await upload.final(b"2 %d" % run.checksum(b"ab"), upload=True)
        upload.close()
        await until(lambda: len(reaped()) == proxy.width)
        step["exited"] = now()
        if observe:
            observe("exited")

        # Only the master can confirm that both previous workers retired cleanly.
        step["free"] = int(await run.ask(port, b"/free"))
        step["credit_queries"] += 1
        require(step["free"] == run.BUDGET, "credit still held")
        if shutdown is not None:
            await shutdown(old)
        else:
            old.stdin.close()
            old.stdin = None
            await until(lambda: old.poll() is not None)
        require(old.returncode == 0, "outgoing application failed")
        step["stopped"] = now()
    finally:
        upload.close()
        fresh.close()


def account(log, ports, workers, offers, steps):
    """Verify the worker and port agree before using the single-origin offer checker."""
    require(len(set(ports)) == 3 and len(set(workers)) == 6 and len(workers) == 6, "wrong generations")
    probes = {"-1": (0, "POST /sum"), "-2": (1, "GET /echo"),
              "-3": (1, "POST /sum"), "-4": (2, "GET /echo")}
    steady, routed, totals = [], {}, [0, 0, 0]
    for line in log.splitlines(keepends=True):
        worker, tag, fields = line.split(" ", 2)
        generation, slot = divmod(workers.index(worker), 2)
        suffix = f" PASSED 127.0.0.1:{ports[generation]} 200 200\n"
        require(fields.endswith(suffix), "wrong origin, retry or unsuccessful reply")
        totals[generation] += 1
        if tag in probes:
            require(probes.pop(tag) == (generation, fields.removesuffix(suffix)), "misrouted probe")
            if fields.startswith("POST"):
                require(slot != steps[generation]["first_worker"], "wrong worker held the upload")
        else:
            routed[int(tag)] = generation
            steady.append(tag + " " + fields.replace(suffix, f" PASSED 127.0.0.1:{ports[0]} 200 200\n"))
    require(not probes, "missing probe")
    attempts.check_log("".join(steady), ports[0], offers)
    for lane in offers["lanes"]:
        for ordinal, outcome, start_ns, finish_ns in lane["turns"]:
            if outcome != "checked":
                continue
            generation = routed[ordinal]
            if generation:
                require(finish_ns > steps[generation - 1]["reload"], "early switch")
            if generation < 2:
                require(start_ns < steps[generation]["fresh"], "late switch")
    return totals


def trace(steps):
    for label, step in zip(("promotion", "rollback"), steps, strict=True):
        print(f'trace "C# {label}"\n  from scenario 1 seed 0')
        print("  observes " + ", ".join(MARKS) + "\n  expect holds")
        for tick, name in enumerate(sorted(MARKS, key=step.__getitem__)):
            print(f"  {name} {tick}")


def sample(report, now):
    # Linux steal time is a CPU-wide observation, not a process measurement.
    cpus = [line.split() for line in Path("/proc/stat").read_text().splitlines()
            if line.startswith("cpu") and line[3].isdigit()]
    report["cpu_samples"].append(dict(elapsed_ns=now(), steal_ticks={r[0]: int(r[8]) for r in cpus}))


async def exercise(hosts, proxy, current, commands, report, *, monitor=None):
    seconds = report["seconds"]
    traffic = Fresh(proxy.port, 0, demand.TARGET, None)
    traffic.count = seconds * demand.TARGET // run.STEADY
    traffic.rows = [None] * run.STEADY
    traffic.indices = iter(range(run.STEADY))
    traffic.start_ns = monotonic_ns()

    def now():
        return monotonic_ns() - traffic.start_ns

    sample(report, now)
    async with asyncio.TaskGroup() as group:
        for _ in range(run.STEADY):
            group.create_task(traffic.steady(None))
        switches = monitor.switches if monitor else (demand.SECONDS, 2 * demand.SECONDS)
        for boundary in range(demand.SECONDS, seconds, demand.SECONDS):
            await asyncio.sleep(max(0, boundary - now() / paced.SECOND))
            if monitor:
                monitor.record(now, "window", len(report["switches"]), current)
            if boundary not in switches:
                continue
            i = switches.index(boundary)
            sample(report, now)
            step = dict(launch=now())
            report["switches"].append(step)
            if monitor:
                totals = report["outcomes"][i + 1]
            else:
                totals = report["outcomes"] if i == 0 else None
            if hasattr(monitor, "start_service"):
                port, replacement = await asyncio.to_thread(monitor.start_service, i + 1, totals)
            else:
                port, replacement = await asyncio.to_thread(
                    start, hosts, commands[1 - i], report["service_cpus"], totals,
                    monitor.groups[i + 1] if monitor else None)
            require(port not in proxy.origins, "reused origin port")
            proxy.origins.append(port)
            step["ready"] = now()
            def observe(event):
                monitor.record(now, event, i, current, replacement)

            if monitor:
                observe("ready")
            change = None
            if hasattr(monitor, "reload_controller"):
                change = monitor.reload_controller(proxy, current, replacement)
            async with asyncio.timeout(paced.EXCHANGE_TIMEOUT):
                await swap(proxy, i, current, now, step, observe if monitor else None, change=change,
                           shutdown=getattr(monitor, "shutdown", None))
            current = replacement

    sample(report, now)
    if monitor:
        monitor.record(now, "end", 2, current)
    offers = dict(period=0, seconds=seconds, rate=demand.TARGET, **paced.summarize(traffic.rows, traffic.count))
    if monitor:
        monitor.save(offers, proxy)
    score(offers, report)
    report["final_free"] = int(await run.ask(proxy.origins[-1], b"/free"))
    require(report["final_free"] == run.BUDGET, "rollback credit still held")
    log = (proxy.root / "attempts.log").read_text()
    report["attempts"] = account(log, proxy.origins, proxy.state()[0], offers, report["switches"])
    if hasattr(monitor, "shutdown"):
        await monitor.shutdown(current)


def score(offers, report):
    replay.check(offers)
    # Locate missed starts relative to process startup and both reloads.
    report["skipped_per_second"] = [0] * offers["seconds"]
    for lane in offers["lanes"]:
        for ordinal, result, _, _ in lane["turns"]:
            if result == "skipped":
                report["skipped_per_second"][ordinal // demand.TARGET] += 1
    issues = report["issues"]
    for window in continuous.windows(offers):
        issues.extend(demand.check_period(window, demand.TARGET))
        if window["slowest_get_ns"] > run.SLOWEST * paced.SECOND:
            issues.append("small GET exceeded budget")
        window["least_checked"] = min(lane["checked"] for lane in window.pop("lanes"))
        report["windows"].append(window)
    if offers["refused"]:
        issues.append("unexpected refusal")
    # The two probes on each switch are extra. Only count paced replies here.
    ends = sorted(end for lane in offers["lanes"] for _, result, _, end in lane["turns"] if result == "checked")
    for step in report["switches"]:
        step["steady_replies"] = sum(step["reload"] <= end < step["stopped"] for end in ends)
        require(step["steady_replies"] > 0, "no checked traffic during switch")


def capture(args, report, *, monitor=None):
    targets = monitor.targets if monitor else [edge.select(BASE / v[:8], "dotnet", v) for v in VERSIONS]
    versions = [target.record["revision"] for target in targets]
    edge.distinct(targets[0].record, targets[0].digest, targets[1])
    report.update(builds=[t.identity() for t in targets], nginx=edge.fingerprint(args.nginx),
                  template=sha256(template().encode()).hexdigest())
    inputs = (BASE / versions[1][:8] / "interop/SHA256SUMS").read_text().splitlines()
    require(f'{report["nginx"]}  peers/nginx/objs/nginx' in inputs, "wrong nginx")
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        commands, checks = zip(*(edge.stage(root / v[:8], archive, target)
                                  for v, archive, target in zip(versions, args.archives, targets, strict=True)))
        for check in checks:
            check()
        with ExitStack() as services:
            cpus = os.sched_getaffinity(0)
            services.callback(os.sched_setaffinity, 0, cpus)
            if args.driver_cpu is not None:
                require(args.driver_cpu in cpus and len(cpus) > 1, "invalid driver CPU")
            report.update(service_cpus=sorted(cpus - {args.driver_cpu}), driver_cpu=args.driver_cpu,
                          ticks_per_second=os.sysconf("SC_CLK_TCK"), cpu_samples=[])
            if hasattr(monitor, "start_service"):
                port, current = monitor.start_service(0, report["outcomes"][0])
            else:
                port, current = start(services, commands[0], report["service_cpus"],
                                      totals=report["outcomes"][0] if monitor else None,
                                      group=monitor.groups[0] if monitor else None)
            if monitor:
                monitor.record(lambda: 0, "baseline", 0, current)
            proxy = Proxy(root, [free_port(), port], 2)
            proxy.start(args.nginx.resolve(), services)
            if args.driver_cpu is not None:
                os.sched_setaffinity(0, {args.driver_cpu})
            asyncio.run(exercise(services, proxy, current, commands, report, monitor=monitor))
        report["drained"] = True
        for check in checks:
            check()
        require(report["nginx"] == edge.fingerprint(args.nginx), "nginx changed")
        report["checked_after"] = True
        if monitor:
            monitor.check_outcomes(report)
        else:
            # The original RC6 → RC8 → RC6 rehearsal predates counters on the fallback.
            expected = report["attempts"][1] + report["switches"][1]["credit_queries"]
            totals = report["outcomes"]
            require(totals["Completed"] == expected == sum(totals.values()), "candidate accounting")
        trace(report["switches"])
        require(not report["issues"], "traffic misses")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nginx", type=Path)
    parser.add_argument("archives", type=Path, nargs=2, help="RC6 then RC8 load ZIPs")
    parser.add_argument("output", type=Path)
    parser.add_argument("--driver-cpu", type=int, help="exclude this CPU from both nginx and the origins")
    args = parser.parse_args()
    report = dict(seconds=SECONDS, rate=demand.TARGET, switches=[], windows=[], outcomes={}, issues=[])
    with args.output.open("x") as output:
        try:
            capture(args, report)
        except BaseException as exc:
            report["failure"] = type(exc).__name__
            raise
        finally:
            print(json.dumps(report, indent=2), file=output)
