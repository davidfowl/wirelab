"""One private nginx instance per comparison. Check both legs in its access log."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from bench.rollout.canary.trial import free_port, stop, wait_ready

TEMPLATE = Path(__file__).with_name("nginx.conf.in")


def identity(nginx):
    return dict(binary=sha256(nginx.read_bytes()).hexdigest(),
                template=sha256(TEMPLATE.read_bytes()).hexdigest())


def observations(text, origin):
    if text and not text.endswith("\n"):
        raise ValueError("partial access log line")
    rows = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) != 7 or fields.pop(4) != f"127.0.0.1:{origin}":
            raise ValueError("expected one upstream attempt to the selected origin")
        rows.append(" ".join(fields))
    return rows


def validate(lines):
    if not lines:
        raise ValueError("no upstream observations")
    connection = lines[0].partition(" ")[0]
    if not connection.isdecimal() or lines != [f"{connection} 1 POST /first 200 200",
                                               f"{connection} 2 GET /next 204 204"]:
        raise ValueError("expected one POST and one GET on the same downstream connection")


@contextmanager
def logged_edge(nginx, origin, row):
    """Leave the complete access log available for the caller's exchange profile."""
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "logs").mkdir()
        port = free_port()
        config = root / "nginx.conf"
        config.write_text(TEMPLATE.read_text().replace("EDGE_PORT", str(port)).replace("ORIGIN_PORT", str(origin)))
        command = [nginx, "-p", directory + "/", "-e", "stderr", "-c", config]
        subprocess.run([*command, "-t", "-q"], check=True)
        proc = subprocess.Popen(command)
        try:
            wait_ready(proc, port)
            yield port
        finally:
            stop(proc)
            row["log"] = (root / "attempts.log").read_text()


@contextmanager
def edge(nginx, origin, row):
    raw = {}
    try:
        with logged_edge(nginx, origin, raw) as port:
            yield port
    finally:
        if "log" in raw:
            row["proxy"] = observations(raw["log"], origin)
    validate(row["proxy"])
