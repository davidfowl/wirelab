"""Compare origin connections on loopback, independently of downstream reuse."""
from contextlib import closing
from http.client import HTTPConnection

from .. import trial
from ..automatic import examples
from ..automatic.loss import wait_for
from ..automatic.run import main, persistent
from .record import record


def keepalive_template():
    """Change only the origin pool and Connection field in the stock template."""
    text = (trial.HERE / "nginx.conf.in").read_text()
    changes = [
        ("http {", "http {\n    upstream example { server 127.0.0.1:ORIGIN_PORT; keepalive 1; }"),
        ("proxy_set_header Connection close;", 'proxy_set_header Connection "";'),
        ("proxy_pass http://127.0.0.1:ORIGIN_PORT/;", "proxy_pass http://example/;"),
    ]
    for old, new in changes:
        if text.count(old) != 1:
            raise ValueError("unexpected nginx template")
        text = text.replace(old, new)
    return text


def summarize(counts, forwarded, *, control=None):
    """One completed first request per observed origin connection."""
    if control not in (None, "close", "keepalive"):
        raise ValueError("unknown control")
    if any(type(n) is not int or n < 1 for n in counts) or sum(counts) != forwarded:
        raise ValueError("origin counts disagree with edge")
    if control == "close" and sorted(counts) != [1, 1]:
        raise ValueError("expected two origin connections")
    if control == "keepalive" and counts != [2]:
        raise ValueError("expected two GETs on one origin connection")
    later = forwarded - len(counts)
    outcome = "control" if control else ("reused" if later else "inconclusive")
    return dict(outcome=outcome, first=len(counts), subsequent=later,
                requests_per_socket=sorted(counts))


def pair(nginx, origin, *, keepalive):
    # Force both requests through nginx. Keep the first downstream socket
    # open while the second uses a fresh connection, then repeat after disarm.
    template = keepalive_template() if keepalive else None
    with record(origin, keepalive) as (port, counts):
        with trial.edge(nginx, port, all_requests=True, template=template) as (edge, flag, log), \
                closing(HTTPConnection(trial.HOST, edge, timeout=2)) as peer:
            peer.connect()
            original = peer.sock
            flag.touch(exist_ok=False)
            try:
                persistent(peer, original)
                trial.request(edge, trial.PATH)
            finally:
                flag.unlink()
            persistent(peer, original)
            trial.request(edge, trial.PATH)
            wait_for(lambda: log.read_bytes().count(b"\n") >= 4, "missing control replies")
            rows = [line.split()[:5] for line in log.read_text().splitlines()]
            sent = ["candidate", "1", "200", "200", str(len(trial.BODY))]
            local = ["local", "1", "-", "200", str(len(trial.BODY))]
            if rows != [sent, sent, local, local]:
                raise ValueError("unexpected forwarding or fallback in control")
    return summarize(counts, 2, control="keepalive" if keepalive else "close")


def exercise(nginx, app, origin):
    close = pair(nginx, origin, keepalive=False)
    pooled = pair(nginx, origin, keepalive=True)
    with record(origin, True) as (port, counts):
        def edge(binary, direct):
            if direct != origin:
                raise ValueError("direct probes must bypass the relay")
            return trial.edge(binary, port, template=keepalive_template())

        # The existing monitor still probes the real application and checks
        # the full access log after rollback, including late responses.
        observation = examples.exercise(nginx, app, origin, edge=edge)
    total = observation["drained"]["total"]
    if total["fallback"] or observation["after_off_attempts"]:
        raise ValueError("masked failure or upstream traffic after disarm")
    sample = summarize(counts, total["candidate"])
    return dict(close=close, keepalive=pooled, sample=sample, observation=observation)


if __name__ == "__main__":
    main(exercise)
