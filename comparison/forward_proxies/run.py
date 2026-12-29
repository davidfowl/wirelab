"""Send our clients through real forward proxies and check both links.

A recorder between client and proxy keeps what the client sent. Two scripted
origins keep what the proxy sent on. Every proxy runs open and with a login."""
import argparse
import base64
from contextlib import contextmanager
import csv
import os
from pathlib import Path
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
CLIENTS = {
    "C#": ["dotnet", str(ROOT / "tests/library/csharp/bin/Release/net11.0/Checks.dll")],
    "Blood": [str(ROOT / "tests/library/blood/checks")],
    "Rattle": [os.environ.get("RATTLE_CHECKS", str(ROOT / "src/rattle/bazel-bin/handler_checks"))],
}
# Tinyproxy closes after each reply and does not say so. One request at a time.
ONCE = {"Tinyproxy"}
USER, SECRET = "ann", "open-sesame"
LOGIN = "Basic " + base64.b64encode(f"{USER}:{SECRET}".encode()).decode()
WRONG = "Basic " + base64.b64encode(f"{USER}:wrong".encode()).decode()
BODY = "a=1&b=two words"

SQUID = """http_port 127.0.0.1:{port}
pid_filename {dir}/pid
cache_log {dir}/error.log
access_log none
cache deny all
coredump_dir {dir}
shutdown_lifetime 0 seconds
acl all_methods method CONNECT
{auth}
http_access deny all
"""
SQUID_LOGIN = """auth_param basic program /usr/lib/squid/basic_ncsa_auth {dir}/users
auth_param basic children 1
auth_param basic realm test
acl known proxy_auth REQUIRED
http_access allow known"""
APACHE = """ServerRoot {dir}
ServerName proxy.test
PidFile {dir}/pid
ErrorLog {dir}/error.log
Listen 127.0.0.1:{port}
User www-data
Group www-data
LoadModule mpm_event_module /usr/lib/apache2/modules/mod_mpm_event.so
LoadModule authn_core_module /usr/lib/apache2/modules/mod_authn_core.so
LoadModule authn_file_module /usr/lib/apache2/modules/mod_authn_file.so
LoadModule authz_core_module /usr/lib/apache2/modules/mod_authz_core.so
LoadModule authz_user_module /usr/lib/apache2/modules/mod_authz_user.so
LoadModule auth_basic_module /usr/lib/apache2/modules/mod_auth_basic.so
LoadModule proxy_module /usr/lib/apache2/modules/mod_proxy.so
LoadModule proxy_http_module /usr/lib/apache2/modules/mod_proxy_http.so
LoadModule proxy_connect_module /usr/lib/apache2/modules/mod_proxy_connect.so
ProxyRequests On
ProxyVia On
AllowCONNECT 1-65535
<Proxy "*">
{auth}
</Proxy>
"""
APACHE_LOGIN = """AuthType Basic
AuthName test
AuthUserFile {dir}/users
Require valid-user"""
TINYPROXY = """Port {port}
Listen 127.0.0.1
Timeout 20
LogFile "{dir}/error.log"
PidFile "{dir}/pid"
MaxClients 20
Allow 127.0.0.1
{auth}
"""
PROXIES = {
    "Squid": (SQUID, "http_access allow all", SQUID_LOGIN, ["squid", "-N", "-f", "{conf}"]),
    "Apache": (APACHE, "Require all granted", APACHE_LOGIN, ["apache2", "-X", "-f", "{conf}"]),
    "Tinyproxy": (TINYPROXY, "", f"BasicAuth {USER} {SECRET}", ["tinyproxy", "-d", "-c", "{conf}"]),
}


def free_port():
    with socket.create_server(("127.0.0.1", 0)) as probe:
        return probe.getsockname()[1]


class Origin:
    """Answer each request with its own name and keep the bytes that came."""
    def __init__(self, name):
        self.name, self.requests = name, []
        self.server = socket.create_server(("127.0.0.1", 0), backlog=32)
        self.port = self.server.getsockname()[1]
        self.authority = f"127.0.0.1:{self.port}"
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            peer, _ = self.server.accept()
            threading.Thread(target=self.serve, args=(peer,), daemon=True).start()

    def serve(self, peer):
        with peer, peer.makefile("rb") as reader:
            first = reader.read(4)
            if first == b"ping":
                self.requests.append(first)
                peer.sendall(b"pong")
                return
            while line := first + reader.readline():
                first = b""
                fields = []
                while (field := reader.readline()) not in (b"\r\n", b""):
                    fields.append(field.rstrip(b"\r\n"))
                named = {field.partition(b":")[0].lower(): field.partition(b":")[2].strip() for field in fields}
                body = b""
                if b"chunked" in named.get(b"transfer-encoding", b""):
                    while size := int(reader.readline(), 16):
                        body += reader.read(size)
                        reader.readline()
                    reader.readline()
                else:
                    body = reader.read(int(named.get(b"content-length", 0)))
                self.requests.append((line.rstrip(b"\r\n"), named, body))
                content = self.name.encode()
                peer.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nX-Origin: %s\r\n\r\n" % (len(content), content)
                             + (b"" if line.startswith(b"HEAD ") else content))


class Recorder:
    """Forward bytes unchanged. Keep what the client sent on each connection."""
    def __init__(self, target):
        self.target, self.sent = target, []
        self.server = socket.create_server(("127.0.0.1", 0), backlog=32)
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            front, _ = self.server.accept()
            back = socket.create_connection(("127.0.0.1", self.target))
            self.sent.append(b"")
            threading.Thread(target=self.relay, args=(front, back, len(self.sent) - 1), daemon=True).start()

    def relay(self, front, back, number):
        other = {front: back, back: front}
        reading = [front, back]
        with front, back:
            try:
                while reading:
                    for source in select.select(reading, [], [])[0]:
                        if data := source.recv(65536):
                            if source is front:
                                self.sent[number] += data
                            other[source].sendall(data)
                        else:
                            reading.remove(source)
                            other[source].shutdown(socket.SHUT_WR)
            except OSError:
                # Pass a reset on as a reset. As a plain end it would make a cut reply look whole.
                for peer in (front, back):
                    peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))


@contextmanager
def proxy(name, login):
    template, open_rule, login_rule, command = PROXIES[name]
    with tempfile.TemporaryDirectory(prefix="forward-") as folder:
        folder = Path(folder)
        folder.chmod(0o777)
        port = free_port()
        hashed = subprocess.run(["openssl", "passwd", "-apr1", SECRET], capture_output=True, text=True, check=True).stdout
        (folder / "users").write_text(f"{USER}:{hashed}")
        rule = (login_rule if login else open_rule).replace("{dir}", str(folder))
        conf = folder / "conf"
        conf.write_text(template.format(dir=folder, port=port, auth=rule))
        with (folder / "output").open("wb") as output:
            proc = subprocess.Popen([part.format(conf=conf) for part in command], stdout=output, stderr=output)
        try:
            for _ in range(200):
                if proc.poll() is not None:
                    raise RuntimeError(f"{name} stopped: {(folder / 'output').read_text()[-800:]}")
                try:
                    socket.create_connection(("127.0.0.1", port), 1).close()
                    break
                except ConnectionRefusedError:
                    time.sleep(.05)
            yield port
        finally:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def replies(output):
    """What the probe printed: a status line, fields, an empty line and content for each reply."""
    found = []
    while output:
        line, _, output = output.partition(b"\n")
        status, size = map(int, line.split())
        fields = {}
        while not output.startswith(b"\n"):
            field, _, output = output.partition(b"\n")
            key, _, value = field.partition(b":")
            fields[key.lower()] = value
        found.append((status, fields, output[1:1 + size]))
        output = output[1 + size:]
    return found


class Trial:
    def __init__(self, name, client, port, origins):
        self.name, self.client, self.origins = name, client, origins
        self.recorder = Recorder(port)

    def run(self, *args):
        for origin in self.origins:
            origin.requests.clear()
        self.recorder.sent.clear()
        return subprocess.run([*self.client, args[0], str(self.recorder.port), *args[1:]], capture_output=True, timeout=20)

    def send(self, method, target, body="", field=("", "")):
        result = self.run("--proxied", method, target, body, *field, *(origin.authority for origin in self.origins))
        assert result.returncode == 0, result.stderr[-300:]
        return replies(result.stdout)

    def tunnel(self, *fields):
        return self.run("--handshake", "5000", "connect", self.origins[0].authority, "-", *fields)


def forwarded(trial, method, target, body="", field=("", "")):
    """Each origin gets its own request in origin form, and each reply is its own."""
    altered = ""
    found = trial.send(method, target, body, field)
    first = trial.recorder.sent
    assert len(first) == 1, first
    for origin, (status, fields, content) in zip(trial.origins, found):
        assert status == 200 and fields[b"x-origin"] == origin.name.encode(), (status, fields)
        assert content == (b"" if method == "HEAD" else origin.name.encode()), content
        [(line, named, received)] = origin.requests
        wanted = f"{method} {target} HTTP/1.1".encode()
        # RFC 9112 §3.2.4 asks the last proxy to send the asterisk. We record that these do not.
        if target == "*" and line == b"OPTIONS / HTTP/1.1":
            altered = ", the proxy sent / to the origin"
        else:
            assert line == wanted, (line, wanted)
        assert named[b"host"] == origin.authority.encode(), named
        assert received == body.encode(), received
        assert b"proxy-authorization" not in named, "the origin saw the proxy's password"
        path = "" if target == "*" else target
        assert f"{method} http://{origin.authority}{path} HTTP/1.1\r\nHost: {origin.authority}\r\n".encode() in first[0], first
    for origin in trial.origins[len(found):]:
        assert not origin.requests, "a request was sent after the proxy closed"
    return f"{len(found)} on one connection{altered}"


def refused(trial, method, target, body="", field=("", "")):
    if trial.name == "Tinyproxy" and body:
        # It does not read the upload, so its close is a reset. Its 407 has no length and
        # only a clean close would end it. A client must not call that reply complete.
        result = trial.run("--proxied", method, target, body, *field, trial.origins[0].authority)
        assert result.returncode != 0 and not result.stdout, result.stdout
        assert not trial.origins[0].requests, "a refused request reached the origin"
        return "the proxy reset the connection, no reply reported"
    wanted, challenge = 407, b"proxy-authenticate"
    if trial.name == "Tinyproxy" and field[1] == WRONG:
        wanted, challenge = 401, None  # Not what RFC 9110 §15.5.8 asks of a proxy.
    found = trial.send(method, target, body, field)
    assert all(not origin.requests for origin in trial.origins), "a refused request reached the origin"
    for status, fields, _ in found:
        assert status == wanted, status
        assert challenge is None or fields[challenge].lower().startswith(b"basic"), fields
    return f"{wanted}, {len(found)} on one connection"


def tunnel(trial, *fields):
    result = trial.tunnel(*fields)
    assert result.returncode == 0, (result.returncode, result.stdout[-200:], result.stderr[-300:])
    line, _, rest = result.stdout.partition(b"\n")
    assert line == b"switched 200" and rest.endswith(b"\npong"), result.stdout
    assert trial.origins[0].requests == [b"ping"], trial.origins[0].requests
    return "open"


def no_tunnel(trial, *fields):
    result = trial.tunnel(*fields)
    line, _, rest = result.stdout.partition(b"\n")
    assert line == b"refused 407" and b"proxy-authenticate:basic" in rest.lower(), (result.stdout[:300], result.stderr[-300:])
    assert not trial.origins[0].requests, "a refused tunnel reached the origin"
    return "407 with its fields"


PROOF = ("Proxy-Authorization", LOGIN)
OPEN = [
    ("GET", forwarded, ("GET", "/a?b=c%20d")),
    ("HEAD", forwarded, ("HEAD", "/")),
    ("POST", forwarded, ("POST", "/form", BODY)),
    ("OPTIONS *", forwarded, ("OPTIONS", "*")),
    ("origin's own login", forwarded, ("GET", "/", "", ("Authorization", LOGIN))),
    ("CONNECT", tunnel, ()),
]
LOCKED = [
    ("GET without login", refused, ("GET", "/")),
    ("GET with a wrong login", refused, ("GET", "/", "", ("Proxy-Authorization", WRONG))),
    ("POST without login", refused, ("POST", "/form", BODY)),
    ("GET with login", forwarded, ("GET", "/", "", PROOF)),
    ("POST with login", forwarded, ("POST", "/form", BODY, PROOF)),
    ("CONNECT without login", no_tunnel, ()),
    ("CONNECT with login", tunnel, PROOF),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proxy", choices=PROXIES, action="append")
    parser.add_argument("--client", choices=CLIENTS, action="append")
    options = parser.parse_args()
    origins = [Origin("first"), Origin("second")]
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("proxy", "client", "case", "result"))
    failures = 0
    for name in options.proxy or PROXIES:
        assert shutil.which(PROXIES[name][3][0]), f"install {name} first"
        for login, cases in ((False, OPEN), (True, LOCKED)):
            with proxy(name, login) as port:
                for client in options.client or CLIENTS:
                    trial = Trial(name, CLIENTS[client], port, origins[:1] if name in ONCE else origins)
                    for case, check, args in cases:
                        try:
                            result = check(trial, *args)
                        except (AssertionError, KeyError, ValueError, subprocess.TimeoutExpired) as error:
                            result = f"FAILED {type(error).__name__}: {str(error)[:300]}"
                            failures += 1
                        writer.writerow((name, client, case, result))
                        sys.stdout.flush()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
