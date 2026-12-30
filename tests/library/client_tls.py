"""Check our clients with TLS (spec/TLS.md).

    python3 -m tests.library.client_tls [LANGUAGE...]

First the 43 cases of conformance/tls. Then the cases of client_pool.py once more, with TLS on
every connection, straight and through a CONNECT tunnel. Then what only TLS can bring to an idle
connection. The peer is Python's OpenSSL."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
import queue
import select
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time

from conformance.tls.certificates import make
from conformance.tls.run import check
from tests.library import client_pool
from tests.library.client_pool import Connection, OK, TIMEOUT
from tests.library.clients import STREAMING


class Peer:
    """A TLS server's end that looks like a socket to client_pool.py. The bytes pass through
    memory, so a case can hold them back or send half of them. One thread can read while
    another writes, but OpenSSL allows only one of them at a time in a connection."""

    def __init__(self, raw, context):
        self.raw = raw
        raw.settimeout(TIMEOUT)
        self.incoming, self.outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.tls = context.wrap_bio(self.incoming, self.outgoing, server_side=True)
        self.cut = False
        self.waiting = b""
        self.turn = threading.Lock()
        self.drive(self.tls.do_handshake)

    def drive(self, action):
        while True:
            result, ended = None, True
            with self.turn:
                try:
                    result = action()
                except ssl.SSLWantReadError:
                    ended = False
                data = self.outgoing.read()
            if data:
                self.raw.sendall(data)
            if ended:
                return result
            data = self.raw.recv(1 << 16)
            if not data:
                # Our clients say goodbye (RFC 9112 section 9.8), except when they reset.
                self.cut = True
                raise ConnectionResetError("ended without a close message")
            with self.turn:
                self.incoming.write(data)

    def recv(self, size):
        try:
            return self.drive(lambda: self.tls.read(size))
        except ssl.SSLZeroReturnError:
            return b""

    def seal(self, data):
        """The bytes for this content, not sent."""
        with self.turn:
            self.tls.write(data)
            return self.outgoing.read()

    def goodbye(self):
        with self.turn:
            try:
                self.tls.unwrap()
            except ssl.SSLWantReadError:
                pass
            return self.outgoing.read()

    def setblocking(self, on):
        self.raw.setblocking(on)

    def send(self, data):
        """For a raw socket that does not block. It takes all of the data, or none while older waits."""
        if self.waiting:
            self.waiting = self.waiting[self.raw.send(self.waiting):]
        if self.waiting:
            raise BlockingIOError
        self.waiting = self.seal(data)
        return len(data)

    def sendall(self, data):
        self.raw.sendall(self.waiting)
        self.waiting = b""
        for start in range(0, len(data), 1 << 16):
            self.raw.sendall(self.seal(data[start:start + (1 << 16)]))

    def ready(self):
        """Whether bytes are here already, where select cannot see them."""
        return self.tls.pending() or self.incoming.pending

    def fileno(self):
        return self.raw.fileno()

    def shutdown(self, how):
        self.raw.shutdown(how)

    def settimeout(self, seconds):
        self.raw.settimeout(seconds)

    def setsockopt(self, *args):
        self.raw.setsockopt(*args)

    def close(self):
        self.raw.close()


class Over(Connection):
    def silent(self):
        assert not self.peer.ready(), "sent something"
        super().silent()

    def silent_after(self, end):
        while self.peer.ready() or select.select([self.peer], [], [], client_pool.QUIET)[0]:
            self.data += self.more()
        super().silent_after(end)


class Held(Over):
    """A client whose transport is held open has said goodbye. Its TCP connection must still be there."""

    def silent(self):
        if select.select([self.peer], [], [], client_pool.QUIET)[0]:
            assert self.peer.recv(100) == b"" and not self.peer.cut, "sent something"
        assert not self.data and not select.select([self.peer], [], [], client_pool.QUIET)[0], "closed too soon"


class Ended(Over):
    def ended(self):
        """The goodbye alone is not the end of the connection."""
        super().ended()
        try:
            while self.peer.raw.recv(1 << 16):
                pass
        except ConnectionResetError:
            pass
        except TimeoutError:
            raise AssertionError("the client left the connection open") from None


    def rest(self):
        try:
            super().rest()
        except ConnectionResetError:
            # An upload that stops in the middle can leave half a record, and then no message
            # can follow. The end is there all the same.
            assert self.peer.cut


class HeldEnded(Held, Ended):
    pass


class Bench(client_pool.Bench):
    folder = None
    how = "tls"
    version = None

    def __init__(self, command, *args, extra=(), **others):
        self.kind = HeldEnded if "held" in extra else Ended
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(self.folder / "good.pem", self.folder / "good.key")
        self.context.set_alpn_protocols(["http/1.1"])
        if self.version:
            self.context.minimum_version = self.context.maximum_version = self.version
        super().__init__(command, *args, extra=[*extra, self.how, str(self.folder / "root.pem")], **others)

    def accept(self):
        raw = self.raw = self.listener.accept()[0]
        raw.settimeout(TIMEOUT)
        if self.how == "tunnel":
            head = b""
            while not head.endswith(b"\r\n\r\n"):
                part = raw.recv(4096)
                assert part, "no CONNECT"
                head += part
            assert head.startswith(b"CONNECT origin.test:443 HTTP/1.1\r\n"), head
            raw.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
        self.made.append(self.kind(Peer(raw, self.context), self.seen))
        return self.made[-1]


def bench(command, how, version=None, **others):
    made = type("Bench", (Bench,), {"how": how, "version": version})
    return made(command, **others)


SKIPPED = "does not apply"
VERSIONS = (ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3)


def idle_bytes(command, how):
    """An idle connection that brought content, half a record, an end, a cut or an alert is not used again."""
    half = {
        "content": lambda peer: peer.seal(OK),
        "one byte of content": lambda peer: peer.seal(b"H"),
        "half a record": lambda peer: peer.seal(OK)[:-7],
        "half a record head": lambda peer: peer.seal(OK)[:3],
        "a close message": lambda peer: peer.goodbye(),
        "no record at all": lambda peer: b"HTTP/1.1 200 OK\r\n\r\n",
        "a changed record": lambda peer: peer.seal(OK)[:-1] + b"\0",
    }
    for version in VERSIONS:
        for name, data in half.items():
            with bench(command, how, version) as pool:
                old = pool.one("/1")
                old.peer.raw.sendall(data(old.peer))
                time.sleep(0.05)
                pool.tell("post /2")
                pool.accept().expect("/2")
                pool.says("/2 200")
                try:
                    assert not old.peer.recv(100), f"{name}: it sent something"
                except (ConnectionResetError, ssl.SSLError):
                    pass


def with_reply(command, how):
    """The same bytes in one piece with the reply. They were there before the next request."""
    for version in VERSIONS:
        for more in (lambda peer: peer.seal(OK), lambda peer: peer.seal(OK)[:-7], lambda peer: peer.goodbye()):
            with bench(command, how, version) as pool:
                pool.tell("send /1")
                old = pool.accept()
                assert old.request() == "/1"
                first = old.peer.seal(OK)
                old.peer.raw.sendall(first + more(old.peer))
                pool.says("/1 200")
                time.sleep(0.05)
                pool.tell("post /2")
                pool.accept().expect("/2")
                pool.says("/2 200")


def resumes(command):
    """SslStream could resume for another client too, so there we turned it off."""
    return "HTTP11_SSLSTREAM=1" not in command


def tickets(command, how):
    """Tickets that come late, after the request, are not a reply. The next connection resumes with one."""
    for version in VERSIONS:
        with bench(command, how, version) as pool:
            old = pool.one("/1")
            assert not old.peer.tls.session_reused
            for path in ("/2", "/3"):
                pool.tell("send " + path)
                old.expect(path)
                pool.says(path + " 200")
            old.peer.close()
            time.sleep(0.05)
            pool.tell("send /4")
            new = pool.accept()
            new.expect("/4")
            pool.says("/4 200")
            assert new.peer.tls.session_reused == resumes(command), f"{version}: a full handshake again"
            pool.nobody()
        with bench(command, how, version) as pool:
            assert not pool.one("/1").peer.tls.session_reused, "resumed for another pool"


def silence(command, how):
    """A ticket is no answer to Expect. The content still goes after the usual wait."""
    if command[-1] == "--async":  # Has no Expect.
        return SKIPPED
    for version in VERSIONS:
        with bench(command, how, version) as pool:
            pool.one("/expect")


def says_goodbye(command, how):
    """The close message comes before the end, for an idle connection and for one that ends with its reply."""
    for idle in (True, False):
        with bench(command, how) as pool:
            pool.tell("send /1")
            only = pool.accept()
            assert only.request() == "/1"
            only.answer(OK if idle else OK.replace(b"\r\n\r\n", b"\r\nConnection: close\r\n\r\n"))
            pool.says("/1 200")
            if idle:
                pool.tell("close")
            assert only.peer.recv(100) == b"" and not only.peer.cut, "a cut"
            if idle:
                pool.says("closed")


def cut_reply(command, how):
    """A reply that ends with the connection is whole only after the close message."""
    head = b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n"
    for version in VERSIONS:
        for polite in (True, False):
            with bench(command, how, version) as pool:
                pool.tell("send /1")
                only = pool.accept()
                assert only.request() == "/1"
                data = only.peer.seal(head + b"content")
                # The message alone is the end, also without the end of the TCP connection.
                only.peer.raw.sendall(data + (only.peer.goodbye() if polite else b""))
                if not polite:
                    only.peer.shutdown(socket.SHUT_WR)
                pool.says("/1 200" if polite else "/1 failed ended")


def changed(command, how):
    """A changed record in the middle of a reply fails it."""
    with bench(command, how) as pool:
        pool.tell("send /1")
        only = pool.accept()
        assert only.request() == "/1"
        data = bytearray(only.peer.seal(OK))
        data[-1] ^= 1
        only.peer.raw.sendall(data)
        pool.says("/1 failed ended")


def key_update(command, how):
    """A record that is not content arrives while the connection is idle. It stays in use, and the
    client answers with new keys of its own (RFC 8446 section 4.6.3). Only `openssl s_server` can
    send one when told."""
    if how != "tls":
        return SKIPPED
    folder = Bench.folder
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    server = subprocess.Popen(["openssl", "s_server", "-accept", f"127.0.0.1:{port}", "-cert", folder / "good.pem", "-key", folder / "good.key",
                               "-tls1_3", "-alpn", "http/1.1", "-naccept", "2"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    client = None
    said = queue.Queue()

    def collect(stream, name):
        for line in stream:
            said.put((name, line.decode(errors="replace").strip()))

    def until(name, wanted):
        seen = []
        while True:
            try:
                who, line = said.get(timeout=TIMEOUT)
            except queue.Empty:
                raise AssertionError(f"no {wanted!r} from the {name}, only {seen}") from None
            seen.append(line)
            if who == name and wanted in line:
                return seen

    def tell(process, data):
        process.stdin.write(data)
        process.stdin.flush()

    try:
        threading.Thread(target=collect, args=(server.stdout, "server"), daemon=True).start()
        until("server", "ACCEPT")
        client = subprocess.Popen([*command, "--pool", str(port), "1", "60000", "5000", "tls", str(folder / "root.pem")], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        threading.Thread(target=collect, args=(client.stdout, "client"), daemon=True).start()
        for number in range(1, 4):
            tell(client, f"post /{number}\n".encode())
            seen = until("server", f"POST /{number} ")
            assert number == 1 or not any("BEGIN SSL SESSION" in line for line in seen), "another connection"
            time.sleep(0.05)
            tell(server, OK)
            until("client", f"/{number} 200")
            tell(server, b"K\n")  # Update the keys, and ask for an update.
            time.sleep(0.1)
    finally:
        for process in (server, client):
            if process:
                process.kill()
                process.wait()


def apart(command, how):
    """A session is resumed only by the client that it belongs to, not by an equal one."""
    if how != "tls" or command[-1] == "--async":
        return SKIPPED
    for version in VERSIONS:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(Bench.folder / "good.pem", Bench.folder / "good.key")
        context.minimum_version = context.maximum_version = version
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(TIMEOUT)
            client = subprocess.Popen([*command, "--tls-apart", str(listener.getsockname()[1]), Bench.folder / "root.pem", Bench.folder / "stranger.pem"], stdout=subprocess.DEVNULL)
            resumed = []
            for _ in range(4):
                peer = Peer(listener.accept()[0], context)
                Connection(peer, Counter()).expect("/")
                resumed.append(peer.tls.session_reused)
            assert client.wait(TIMEOUT) == 0
        assert resumed == [False, resumes(command), False, False], f"{version}: resumed {resumed}"


def refusal(command, how):
    """A client that does not trust the certificate says why, closes the connection and has sent no request."""
    with bench(command, how) as pool:
        pool.context.load_cert_chain(pool.folder / "expired.pem", pool.folder / "expired.key")
        pool.tell("send /1")
        try:
            pool.accept()
            raise AssertionError("took an expired certificate")
        except ssl.SSLError as error:
            # SslStream says only that it refuses.
            assert ("CERTIFICATE_EXPIRED" if resumes(command) else "ALERT_HANDSHAKE_FAILURE") in str(error).upper().replace(" ", "_"), error
        pool.says("/1 unopened")
        assert pool.raw.recv(100) == b"", "it stays open"


def early(command, how):
    """What a proxy adds to its answer is not from the server. We speak first, so it refuses."""
    if how != "tunnel":
        return SKIPPED
    with bench(command, how) as pool:
        pool.tell("send /1")
        with pool.listener.accept()[0] as raw:
            raw.settimeout(TIMEOUT)
            assert raw.recv(4096).startswith(b"CONNECT ")
            raw.sendall(b"HTTP/1.1 200 OK\r\n\r\n" + OK)
            start = time.monotonic()
            pool.says("/1 unopened")
            assert time.monotonic() - start < 3, "it went on until the limit of the handshake"


def full(command, how):
    """Content that the caller has in memory meets a peer that does not read yet. It all arrives, and once."""
    if command[-1] == "--async":  # It has a case of its own, client_pool.large.
        return SKIPPED
    with bench(command, how) as pool:
        # Less than the content, so that a write has to wait.
        pool.listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 16)
        pool.tell("send /big")
        only = pool.accept()
        time.sleep(0.2)
        while b"\r\n\r\n" not in only.data:
            only.data += only.more()
        head, _, body = only.data.partition(b"\r\n\r\n")
        parts, size = [body], len(body)
        while size < 4 << 20:
            parts.append(only.more(65536))
            size += len(parts[-1])
        assert b"content-length: 4194304" in head.lower() and b"".join(parts) == bytes(4 << 20), "other content"
        only.data = b""
        only.answer(OK)
        pool.says("/big 200")
        pool.tell("send /2")
        only.expect("/2")
        pool.says("/2 200")


def offered(command, how):
    """Rattle encrypts content before it knows that the socket is full. It must send that once."""
    if how != "tls" or "blood" in command[0] or len(command) > 1:
        return SKIPPED
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(Bench.folder / "good.pem", Bench.folder / "good.key")
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(TIMEOUT)
        client = subprocess.Popen([*command, "--full", str(listener.getsockname()[1]), str(Bench.folder / "root.pem")], stdout=subprocess.PIPE)
        peer = Peer(listener.accept()[0], context)
        assert client.stdout.readline() == b"full true\n"
        content = bytearray()
        while data := peer.recv(1 << 16):
            content += data
        peer.close()
        assert client.wait(TIMEOUT) == 0
        size = 32 << 20
        assert content == (bytes(range(251)) * (size // 251 + 1))[:size], f"other content, {len(content)} bytes"


def mute(command, how):
    """A server that takes the connection and says nothing. The handshake has the limit for connecting."""
    with bench(command, how) as pool:
        pool.tell("send /1")
        with pool.listener.accept()[0] as raw:
            raw.settimeout(TIMEOUT)
            if how == "tunnel":
                assert raw.recv(4096).startswith(b"CONNECT ")
                raw.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
            pool.says("/1 unopened")
            while raw.recv(4096):
                pass


def bare(command, how):
    """A program that asks for TLS and has no layer for it sends nothing."""
    if how != "tls" or "blood" not in command[0] or command[-1] == "--async":
        return SKIPPED
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(TIMEOUT)
        client = subprocess.Popen([command[0], "--bare", str(listener.getsockname()[1])], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        with listener.accept()[0] as raw:
            raw.settimeout(TIMEOUT)
            assert raw.recv(100) == b"", "it sent cleartext"
        assert client.communicate(timeout=TIMEOUT)[0] == b"refused\n"


def without_library(command, how):
    """C# takes SslStream by itself if our library is not beside the program."""
    if command[0] != "dotnet":
        return SKIPPED
    program = Path(command[-1])
    with tempfile.TemporaryDirectory() as folder:
        shutil.copytree(program.parent, folder, dirs_exist_ok=True, ignore=shutil.ignore_patterns("libhttp11_tls*"))
        with bench([*command[:-1], str(Path(folder) / program.name)], how) as pool:
            pool.one("/1").peer.close()
            time.sleep(0.05)
            assert not pool.one("/2").peer.tls.session_reused, "it still has our library"


COMMANDS = {"csharp": STREAMING["csharp"], "blood": ["tests/library/tls/blood/checks"],
            "rattle": ["src/rattle/bazel-bin/tls_checks"]}
# The same client on SslStream, for a machine that cannot load our library.
COMMANDS["csharp-sslstream"] = ["env", "HTTP11_SSLSTREAM=1", *COMMANDS["csharp"]]
for language in ("blood", "rattle"):
    COMMANDS[language + "-async"] = [*COMMANDS[language], "--async"]
# These pools dial by themselves, and have no way to ask a proxy for a tunnel first.
HOW = {"blood-async": ("tls",), "rattle-async": ("tls",)}

OWN = [without_library, early, full, offered, mute, bare, apart, refusal, key_update, idle_bytes, with_reply, tickets, silence, says_goodbye, cut_reply, changed]


def prepare(folder):
    Bench.folder = Path(folder)
    client_pool.Bench = Bench


def main():
    wanted = sys.argv[1:] or COMMANDS
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(6) as pool:
        prepare(make(folder))
        for language in wanted:
            command = COMMANDS[language]
            quick = language.endswith("-async")
            if not quick:
                failed = {name: why for name, why in check([*command, "--tls"], folder=folder).items() if why}
                assert not failed, failed
                print(f"{language}: conformance/tls passed", flush=True)
            # A wrapper hides the socket from TLS as well, and then no connection is used again.
            cases = [case for case in client_pool.own_cases(language) if case[1] is not client_pool.wrapped]
            # Two cases need most of the two seconds of an exchange, so each runs alone. A thousand
            # handshakes take longer than that. 300 are still many more than the 32 threads allowed.
            alone = {client_pool.threads: (300,), client_pool.later: ()}
            runs = []
            for name, case in cases:
                if case in alone:
                    runs.append((name, pool.submit(case, command, *alone[case])))
                    wait([runs[-1][1]])
            runs += [(name, pool.submit(case, command)) for name, case in cases if case not in alone]
            runs += [(f"{case.__name__}, {how}", pool.submit(case, command, how)) for case in OWN for how in HOW.get(language, ("tls", "tunnel"))]
            found, passed = [], 0
            for name, run in runs:
                try:
                    passed += run.result() != SKIPPED
                except Exception as error:  # Also what a careless client makes our peer do.
                    found.append(f"  {name}: {type(error).__name__}: {error}")
            if found:
                raise SystemExit("\n".join([language, *found]))
            print(f"{language}: {passed} cases over TLS passed", flush=True)


if __name__ == "__main__":
    main()
