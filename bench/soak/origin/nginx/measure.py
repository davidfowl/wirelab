"""Compare two private nginx routes with the same archived C# workload on loopback."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns
from unittest.mock import patch

from bench.library import memory, process_clock
from evidence.server_build.b9923a21.rollout import samples
from .. import admission, proxied
from ..split import proxy

ORDER = ("a1", "b1", "b2", "a2")
PACED = proxied.TEMPLATE
ORIGIN = Path(__file__).with_name("origin.conf.in")


def instrument(text):
    """Give the deployment route the paced driver's log and upstream receipt."""
    lines = PACED.read_text().splitlines()

    def line(prefix):
        match, = (s for s in lines if s.lstrip().startswith(prefix))
        return match

    log = "    access_log attempts.log origin;"
    expect = '            proxy_set_header Expect "";'
    if text.splitlines().count(log) != 1 or text.splitlines().count(expect) != 1:
        raise ValueError("expected one origin access log and one Expect override")
    steady = "\n".join((line("map $http_x_wirelab_offer "), line("log_format result "),
                        line("access_log attempts.log result "))).replace(" result ", " steady_result ")
    return text.replace(log, steady).replace(expect, expect + "\n" + line("add_header X-WireLab-Upstream "))


def snapshot(pid, directory, group=None):
    began = monotonic_ns()
    origin = proxied.origin_identity(pid)
    origin.update(rss_kib=memory(pid, "status", "VmRSS"), hwm_kib=memory(pid, "status", "VmHWM"))
    nginx = proxy.snapshot(directory)["processes"]
    for row in (origin, *nginx):
        row["cpu_ns"] = process_clock(row["pid"])()
        if not proxied.origin_identity(row["pid"]).items() <= row.items():
            raise ValueError("process changed during sampling")
    extra = {} if group is None else {"limits": samples.sample(group, pid)}
    return dict(began_ns=began, ended_ns=monotonic_ns(), origin=origin, nginx=nginx, **extra)


@contextmanager
def observe(template, group=None):
    # Both arms use proxied.measure's own startup, workload, recovery and drain.
    server, edge = admission.origin_server, proxied.recorded_edge
    pid = None

    @contextmanager
    def origin(*args, **kwargs):
        nonlocal pid
        with server(*args, **kwargs) as pair:
            pid = pair[1]
            yield pair

    @contextmanager
    def monitored(nginx, port, result):
        with edge(nginx, port, result) as endpoints:
            directory = endpoints[2].parent
            cost = result["cost"] = dict(before=snapshot(pid, directory, group))
            try:
                yield endpoints
            finally:
                cost["after"] = snapshot(pid, directory, group)

    with patch.object(admission, "origin_server", origin), patch.object(proxied, "recorded_edge", monitored), \
            patch.object(proxied, "TEMPLATE", template):
        yield


def measure(nginx: Path, out: Path, *, group_prefix=None):
    exits = {}
    with TemporaryDirectory() as tmp:
        alternate = Path(tmp) / "instrumented.conf.in"
        alternate.write_text(instrument(ORIGIN.read_text()))
        for name in ORDER:
            group = Path(f"{group_prefix}-{name}") if group_prefix is not None else None
            with observe(PACED if name.startswith("a") else alternate, group):
                exits[name] = proxied.measure("C#", nginx, 100, 30, out / f"{name}.jsonl",
                                              origin_group=group, report_outcomes=True)
    return exits
