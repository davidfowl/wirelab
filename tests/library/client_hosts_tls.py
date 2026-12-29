"""Check one client that speaks HTTPS with many hosts (spec/CLIENT-HOSTS.md).

    python3 -m tests.library.client_hosts_tls [LANGUAGE...]

First the cases of client_hosts.py once more, with TLS on every connection. Then what TLS
adds: which host a certificate, a name and a session belong to."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import ssl
import sys
import tempfile
import time

from conformance.tls.certificates import CERTIFICATES, SERVER, make
from tests.library import client_hosts, client_tls
from tests.library.client_tls import VERSIONS

NAMES = [f"DNS:{name}.test" for name in ("a", "b", "c", "d", "e", "f", "g", "aa", "slow", "busy")] + ["DNS:slow.names", "IP:127.0.0.1", "IP:::1"]
NAMES += [f"DNS:{'ab'[i % 2]}{i}.test" for i in range(7)] + [f"DNS:{'ba'[i % 2]}{i}.test" for i in range(7)]
CASES = []


class Bench(client_hosts.Bench):
    usual = 443
    folder = None

    def __init__(self, command, version=None, bare=False, **options):
        self.bare, self.resumes = bare, client_tls.resumes(command)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(self.folder / "hosts.pem", self.folder / "hosts.key")
        self.context.sni_callback = lambda tls, name, _: self.named.__setitem__(tls, name)
        if version:
            self.context.minimum_version = self.context.maximum_version = version
        self.named = {}
        self.extra = ["bare" if bare else str(self.folder / "root.pem")]
        super().__init__(command, **options)

    def over(self, peer, end):
        if self.bare:
            raise OSError(end.recv(100))
        secure = client_tls.Peer(end, self.context)
        end.settimeout(None)
        peer.name, peer.resumed = self.named.get(secure.tls), secure.tls.session_reused
        return secure


def own(name, only="", **options):
    def add(run):
        CASES.append((name, run, options, only))
        return run
    return add


@own("the client names the host and checks its certificate", most=16)
def names(b):
    for i, host in enumerate(("a.test", "b.test:8443", "A.TEST:80")):
        assert (peer := b.ask(str(i), host)).name == host.split(":")[0].lower(), peer.name
    # RFC 6066 section 3 has no names for addresses, and no dot at the end.
    for name, host in (("four", "127.0.0.1"), ("six", "[::1]")):
        assert (peer := b.ask(name, host)).name is None, peer.name
    assert (peer := b.ask("dot", "a.test.")).name == "a.test", peer.name


@own("a certificate for other hosts only")
def wrong(b):
    b.ask("1", "a.test")
    for i, host in enumerate(("h.test", "x.a.test", "127.0.0.2", "[::2]", "h.test")):
        b.fails(f"w{i}", host, "unopened")
        b.until(lambda: len(b.refused) == i + 1, "it did not say why")
        assert ("BAD_CERTIFICATE" if b.resumes else "ALERT_HANDSHAKE_FAILURE") in str(b.refused[-1]).upper().replace(" ", "_"), b.refused[-1]
    assert b.pools() == 1
    b.ask("2", "b.test")


@own("a program that has no layer for TLS sends nothing", only="blood", bare=True)
def bare(b):
    b.fails("1", "a.test", "unopened")
    b.until(lambda: b.refused, "it did not connect")
    assert b.refused[0].args == (b"",), b.refused


def sessions(b):
    """Two connections go. The next one to each host resumes, and one to a third host does not."""
    first = [b.ask(f"f{host}", host) for host in ("a.test", "b.test")]
    assert not any(peer.resumed for peer in first), "resumed for another host"
    for peer in first:
        peer.end.raw.shutdown(2)
    b.until(lambda: not b.peers, "a connection stayed")
    time.sleep(0.05)
    assert not b.ask("c", "c.test").resumed, "resumed for another host"
    for host in ("a.test", "b.test"):
        assert b.ask(f"s{host}", host).resumed == b.resumes, f"{host}: a full handshake again"


for version in VERSIONS:
    own(f"sessions belong to one host, {version.name}", version=version)(sessions)


def prepare(folder):
    Bench.folder = Path(folder)
    make(folder, {"root": CERTIFICATES["root"], "hosts": ("root", -1, 30, "ec", f"subjectAltName={','.join(NAMES)}\n{SERVER}")})


def own_cases(name):
    return [item for item in client_hosts.CASES + CASES if item[3] in name]


def failures(command, cases):
    with ThreadPoolExecutor(4) as pool:
        return [found for found in pool.map(lambda item: client_hosts.attempt(command, item, Bench), cases) if found]


def main():
    with tempfile.TemporaryDirectory() as folder:
        prepare(folder)
        for name in sys.argv[1:] or client_tls.COMMANDS:
            cases = own_cases(name)
            if found := failures(client_tls.COMMANDS[name], cases):
                raise SystemExit("\n  ".join([name, *found]))
            print(name, len(cases), "cases of one client for many hosts passed over TLS", flush=True)


if __name__ == "__main__":
    main()
