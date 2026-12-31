"""Run one paced window through private nginx. Reconcile every steady attempt."""
import argparse
import asyncio
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import time

from bench.rollout.canary import trial
from bench.soak import paced, run
from . import WORKERS, admission, attempts, capacity, demand, limits, outcomes, recovery, replay, resources, settings
from .trial import check_candidate, read_plan

TEMPLATE = Path(__file__).with_name("paced.conf.in")


class Peer(run.Peer):
    ordinal = None

    async def begin(self, line, extra=b""):
        await self.open()
        tag = b"" if self.ordinal is None else b"X-WireLab-Offer: %d\r\n" % self.ordinal
        self.writer.write(line + b" HTTP/1.1\r\nHost: wirelab.test\r\n" + tag + extra + b"\r\n")

    async def final(self, wanted, upload=False):
        status, head = await self.head()
        lines = head.split(b"\r\n")
        upstream = [line for line in lines if line.startswith(b"x-wirelab-upstream:")]
        if upstream != [b"x-wirelab-upstream: %d" % status]:
            raise ValueError("missing or mismatched upstream attempt")
        refused = upload and status == 503
        if status != 200 and not refused:
            raise ValueError("unexpected final status")
        body = b"" if refused else wanted
        lengths = [line for line in lines if line.startswith(b"content-length:")]
        if lengths != [b"content-length: %d" % len(body)] or await self.reader.readexactly(len(body)) != body:
            raise ValueError("wrong reply length or bytes")
        # #485, RFC 9112 §§9.3, 9.5. The proxy can finish an early
        # refusal while it still has upload bytes to read. Retire this
        # connection and charge the next dial to the next scheduled offer.
        if refused or b"connection: close" in lines:
            self.close()
        if refused:
            raise run.Refused

    async def get(self, target, wanted):
        await self.begin(b"GET " + target)
        await self.final(wanted)

    async def upload(self, data, total, chunked):
        framing = b"Transfer-Encoding: chunked" if chunked else b"Content-Length: %d" % len(data)
        await self.begin(b"POST /sum", b"Expect: 100-continue\r\n" + framing + b"\r\n")
        # #475. nginx sends Continue before the application can reserve credit.
        if (await self.head())[0] != 100:
            raise ValueError("expected the proxy to invite the upload")
        if chunked:
            for at in range(0, len(data), 40_000):
                part = data[at:at + 40_000]
                self.writer.write(b"%x\r\n%s\r\n" % (len(part), part))
            self.writer.write(b"0\r\n\r\n")
        else:
            self.writer.write(data)
        await self.writer.drain()
        await self.final(b"%d %d" % (len(data), total), upload=True)


class Traffic(paced.Paced):
    peer_type = Peer

    async def exchange(self, peer, index, n):
        peer.ordinal = n * run.STEADY + index
        await super().exchange(peer, index, n)

    # The background uploads also pass through nginx, without a steady offer ID.
    async def burst(self, until):
        async def one():
            peer = Peer(self.port)
            try:
                async with asyncio.timeout(paced.EXCHANGE_TIMEOUT):
                    await peer.upload(run.BIG, run.BIG_SUM, self.random.random() < .5)
                self.served += 1
            except run.Refused:
                self.refused += 1
            except (ValueError, EOFError, OSError, asyncio.LimitOverrunError) as error:
                self.errors.append(f"burst: {type(error).__name__}")
            finally:
                peer.close()

        while time.monotonic() < until - 2:
            await asyncio.gather(*(one() for _ in range(run.BURST)))
            await asyncio.sleep(1)


@contextmanager
def recorded_edge(nginx, origin, result):
    """Keep the Linux log descriptor through worker exit and temporary directory cleanup."""
    result["origin_port"] = origin
    reader = None
    try:
        with trial.edge(nginx, origin, template=TEMPLATE.read_text()) as (port, flag, log):
            reader = log.open("rb")
            yield port, flag, log
    finally:
        if reader is not None:
            with reader:
                text = reader.read().decode("ascii")
            result.update(attempt_log=text, log_rows=text.count("\n"))


def origin_identity(pid):
    ticks, _, inode = limits.identity(Path("/proc") / str(pid), Path("/sys/fs/cgroup"))
    return dict(pid=pid, start_ticks=ticks, group_inode=inode)


def inputs(name, nginx):
    program = Path(run.SERVERS[name][-1])
    files = [program, program.with_name("Http11.dll")] if name == "C#" else [program]
    return dict(app={path.name: sha256(path.read_bytes()).hexdigest() for path in files},
                nginx=sha256(nginx.read_bytes()).hexdigest(), template=sha256(TEMPLATE.read_bytes()).hexdigest())


def measure(name, nginx, rate, seconds, output, *, start_ns=None, plan_path=None, verify_candidate=None,
            origin_group=None, samples=None, report_outcomes=False, control_workers=None):
    if rate <= 0 or rate % run.STEADY or seconds < 3:
        raise ValueError("use a positive rate divisible by 20 and at least three seconds")
    result = dict(server=name, **settings(name), drained=False)
    if control_workers is not None:
        # A diagnostic must never substitute another worker count in a planned run.
        if plan_path is not None or verify_candidate is not None:
            raise ValueError("worker controls cannot use a release plan")
        if name not in ("Blood", "Rattle") or type(control_workers) is not int or not 1 <= control_workers < WORKERS:
            raise ValueError("expected fewer workers on a native origin")
        result["workers"] = control_workers
    if verify_candidate and (not plan_path or origin_group is None or samples is None):
        raise ValueError("candidate capture requires a plan, origin cgroup and sample path")
    if plan_path:
        plan, digest = read_plan(plan_path)
        if report_outcomes:
            raise ValueError("select collect_outcomes in the plan instead of --outcomes")
        report_outcomes = plan.get("collect_outcomes", False)
        check_candidate(plan, verify_candidate() if verify_candidate else None)
        # This driver starts the origin on the same monotonic clock.
        if "clock_exchange" in plan or plan["driver_start_ns"] != plan["origin_start_ns"]:
            raise ValueError("the loopback driver and origin share one clock")
        expected = inputs(name, nginx)
        if (any(plan[k] != v for k, v in expected.items()) or name != plan["server"]
                or rate != plan["rate"] or seconds != demand.SECONDS * demand.PERIODS
                or start_ns != plan["driver_start_ns"]):
            raise ValueError("traffic arguments or binaries differ from plan")
        result.update(expected, plan_sha256=digest)
    else:
        result.update(nginx=sha256(nginx.read_bytes()).hexdigest(), template=sha256(TEMPLATE.read_bytes()).hexdigest())
    with output.open("x") as stream:
        def record(row):
            batch = dict(server=name, offers=row)
            if plan_path:
                batch.update(plan_sha256=digest, origin_identity=result["origin_identity"])
            print(json.dumps(batch), file=stream, flush=True)
            result["timing"] = replay.check(row)
            result.update({key: row[key] for key in (*paced.COUNTS, "start_lag_p99_ns", "due_to_check_p99_ns")})
            offers.append(row)

        offers = []
        try:
            selected = origin_group.stat().st_ino if verify_candidate else None
            totals = {} if report_outcomes else None
            with admission.origin_server(name, result["workers"] or WORKERS, run.BUDGET,
                                         connections=result["connections"], group=origin_group,
                                         totals=totals) as (origin, pid):
                if plan_path:
                    result["origin_identity"] = origin_identity(pid)
                    if verify_candidate and result["origin_identity"]["group_inode"] != selected:
                        raise ValueError("origin left the selected cgroup")
                    if not verify_candidate:
                        # Only ordinary controls use a separate manual observer.
                        print(json.dumps(dict(origin_pid=pid, origin_port=origin)), flush=True)
                with recorded_edge(nginx, origin, result) as (port, _, log), ExitStack() as observers:
                    traffic = Traffic(port, 0, rate, record)
                    observed = result["recovery"] = dict(baseline=asyncio.run(recovery.baseline(pid, origin)))
                    if verify_candidate:
                        # #502. Both idle readings must pass before any workload
                        # lane starts. Keep the observer alive through recovery.
                        result["opening"] = observers.enter_context(
                            resources.observing(samples, result["origin_identity"], plan, digest, port=origin))
                        if result["opening"]["sample"].get("listener") != observed["baseline"]["listener"]:
                            raise ValueError("observer and driver saw different listeners")
                        if origin_identity(pid) != result["origin_identity"] or time.monotonic_ns() >= start_ns:
                            raise ValueError("origin changed or start missed after observer readiness")
                    asyncio.run(traffic.run(seconds, start_ns=start_ns))
                    row = offers[0]
                    try:
                        asyncio.run(recovery.observe(traffic, seconds, pid, origin, observed))
                        if reason := recovery.check(observed, row):
                            traffic.errors.append(reason)
                    except TimeoutError:
                        observed["expired_ns"] = time.monotonic_ns() - traffic.start_ns
                        traffic.errors.append("recovery deadline expired")
                    except (OSError, EOFError, ValueError, asyncio.LimitOverrunError) as error:
                        traffic.errors.append(f"recovery observation failed: {type(error).__name__}")
                    result.update(errors=traffic.errors, burst_checked=traffic.served - row["checked"],
                                  burst_refused=traffic.refused - row["refused"],
                                  cut=traffic.cut, resets=traffic.reset)
                    try:
                        asyncio.run(capacity.logged(log, row["attempted"]))
                    except TimeoutError:
                        traffic.errors.append("missing steady log rows")
                try:
                    result["proxy"] = attempts.check_log(result["attempt_log"], origin, row)
                except ValueError as error:
                    traffic.errors.append(str(error))
                result["free"] = int(asyncio.run(asyncio.wait_for(run.ask(origin, b"/free"), 2)))
                if plan_path and (origin_identity(pid) != result["origin_identity"] or inputs(name, nginx) != expected):
                    raise ValueError("origin or inputs changed during traffic")
            result["drained"] = True
            if totals is not None:
                result["outcomes"] = totals
                outcomes.reconcile(result)
            if verify_candidate:
                # #501. A partial recording cannot claim the final file check.
                checked = verify_candidate()
                check_candidate(plan, checked)
                result["candidate"] = checked["candidate"]
        finally:
            print(json.dumps(result), file=stream, flush=True)
    return int(bool(traffic.errors) or result["free"] != run.BUDGET or
               result["timing"]["slowest_get_ns"] > 2 * paced.SECOND or min(traffic.completed) == 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=run.SERVERS)
    parser.add_argument("nginx", type=Path)
    parser.add_argument("--rate", type=int, default=demand.TARGET)
    parser.add_argument("--seconds", type=int, required=True)
    parser.add_argument("--start-ns", type=int, help="scheduled start on the driver's monotonic clock")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--plan", type=Path, help="bind traffic to a predeclared traffic and CPU schedule")
    parser.add_argument("--outcomes", action="store_true", help="collect final origin counts in an unplanned control")
    parser.add_argument("--control-workers", type=int,
                        help="reduce native workers for an unplanned diagnostic, retaining all connection slots")
    args = parser.parse_args()
    if args.start_ns is not None and args.start_ns <= 0:
        parser.error("use a positive monotonic start in nanoseconds")
    raise SystemExit(measure(args.server, args.nginx, args.rate, args.seconds, args.output,
                             start_ns=args.start_ns, plan_path=args.plan, report_outcomes=args.outcomes,
                             control_workers=args.control_workers))
