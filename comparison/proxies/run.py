"""Put real reverse proxies in front of our servers.

Ordinary requests must arrive as sent. Ambiguous ones carry a second request
inside. A relay between proxy and server counts connections. Every proxy adds
one field to each request it forwards. A handler that sees a request without it
has read bytes that the proxy took for something else. A proxy may also end
the first request early and send the second as its own. That is recorded as
"split by the proxy", since both sides then agree on what each request is."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import csv
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
SERVERS = {
    "C#": ["dotnet", str(HERE / "csharp/bin/Release/net11.0/Probe.dll")],
    "Blood": [str(HERE / "blood/proxied")],
    "Rattle": [str(HERE.parents[1] / "src/rattle/bazel-bin/proxied")],
}
PROXIES = ("nginx", "haproxy", "apache", "go")
ROOT = HERE.parents[1]
# The proxies of this repository. Each prints its port and runs until its input ends.
OURS = {
    "our C#": ["dotnet", str(ROOT / "tests/library/csharp/bin/Release/net11.0/Checks.dll")],
    "our Blood": [str(ROOT / "tests/library/blood/checks")],
    "our Rattle": [str(ROOT / "src/rattle/bazel-bin/handler_checks")],
}
HOST = b"Host: a\r\n"
HIDDEN = b"GET /hidden HTTP/1.1\r\nHost: a\r\n\r\n"

NGINX = """daemon off; master_process off; pid {dir}/pid; error_log {dir}/error.log;
events {{ worker_connections 512; }}
http {{
  access_log off; client_body_temp_path {dir}/b; proxy_temp_path {dir}/p;
  fastcgi_temp_path {dir}/f; uwsgi_temp_path {dir}/u; scgi_temp_path {dir}/s;
  upstream origin {{ server 127.0.0.1:{origin}; keepalive 8; }}
  server {{
    listen 127.0.0.1:{port};
    location / {{
      proxy_pass http://origin; proxy_http_version 1.1; proxy_request_buffering off;
      proxy_set_header Connection ""; proxy_set_header Host $host; proxy_set_header X-Proxied 1;
    }}
  }}
}}
"""
HAPROXY = """defaults
  mode http
  timeout connect 5s
  timeout client 10s
  timeout server 10s
listen front
  bind 127.0.0.1:{port}
  http-reuse always
  http-request set-header X-Proxied 1
  server origin 127.0.0.1:{origin}
"""
APACHE = """ServerRoot {dir}
ServerName a
PidFile {dir}/pid
ErrorLog {dir}/error.log
Listen 127.0.0.1:{port}
User www-data
Group www-data
LoadModule mpm_event_module /usr/lib/apache2/modules/mod_mpm_event.so
LoadModule authz_core_module /usr/lib/apache2/modules/mod_authz_core.so
LoadModule headers_module /usr/lib/apache2/modules/mod_headers.so
LoadModule proxy_module /usr/lib/apache2/modules/mod_proxy.so
LoadModule proxy_http_module /usr/lib/apache2/modules/mod_proxy_http.so
RequestHeader set X-Proxied 1
ProxyPass / http://127.0.0.1:{origin}/ keepalive=On
"""


def checksum(data):
    total = 0
    for byte in data:
        total = (total * 31 + byte) & 0xffffffff
    return total


def free_port():
    with socket.create_server(("127.0.0.1", 0)) as probe:
        return probe.getsockname()[1]


class Relay:
    """Forward bytes unchanged and count connections."""
    def __init__(self, target):
        self.target, self.connections = target, 0
        self.server = socket.create_server(("127.0.0.1", 0), backlog=128)
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try:
                front, _ = self.server.accept()
            except OSError:
                return
            back = socket.create_connection(("127.0.0.1", self.target))
            self.connections += 1
            for source, sink in ((front, back), (back, front)):
                threading.Thread(target=self.pump, args=(source, sink), daemon=True).start()

    def pump(self, source, sink):
        try:
            while data := source.recv(65536):
                sink.sendall(data)
            sink.shutdown(socket.SHUT_WR)
        except OSError:
            for peer in (source, sink):
                try:
                    peer.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass


def read_reply(peer, method):
    data = b""
    while True:
        while b"\r\n\r\n" not in data:
            if not (part := peer.recv(65536)):
                raise EOFError(f"closed after {data[:60]}")
            data += part
        head, _, data = data.partition(b"\r\n\r\n")
        status = int(head[9:12])
        if status >= 200:
            break
    fields = {}
    for line in head.split(b"\r\n")[1:]:
        name, _, value = line.partition(b":")
        fields[name.lower()] = value.strip()

    def more():
        nonlocal data
        if not (part := peer.recv(65536)):
            raise EOFError("reply cut short")
        data += part

    if method == b"HEAD" or status in (204, 304):
        return status, fields, b""
    if b"chunked" in fields.get(b"transfer-encoding", b"").lower():
        body = b""
        while True:
            while b"\r\n" not in data:
                more()
            size, _, data = data.partition(b"\r\n")
            size = int(size.split(b";")[0], 16)
            if size == 0:
                while not (data.startswith(b"\r\n") or b"\r\n\r\n" in data):
                    more()
                return status, fields, body
            while len(data) < size + 2:
                more()
            body, data = body + data[:size], data[size + 2:]
    if b"content-length" in fields:
        while len(data) < int(fields[b"content-length"]):
            more()
        return status, fields, data[:int(fields[b"content-length"])]
    while part := peer.recv(65536):
        data += part
    return status, fields, data


def exchange(port, request, method=b"GET", wait=10, later=b"", linger=0):
    with socket.create_connection(("127.0.0.1", port), wait) as peer:
        peer.settimeout(wait)
        peer.sendall(request)
        if later:
            # Expect: wait for 100 Continue, as a careful client does.
            first = peer.recv(65536)
            if not first.startswith(b"HTTP/1.1 100"):
                raise AssertionError(f"no 100 Continue: {first[:60]}")
            peer.sendall(later)
        reply = read_reply(peer, method)
        time.sleep(linger)  # Leaving at once could cancel a second request.
        return reply


def chunks(data, size, tail=b"0\r\n\r\n", extension=b""):
    return b"".join(b"%x%s\r\n%s\r\n" % (len(part), extension, part)
                    for part in (data[at:at + size] for at in range(0, len(data), size))) + tail


BODY = bytes(i % 251 for i in range(70000))
# Name, method, target, fields, content on the wire, content, trailer the handler should see.
ORDINARY = [
    ("GET", b"GET", b"/a?b=c%20d", b"", b"", b"", "-"),
    ("HEAD", b"HEAD", b"/large", b"", b"", b"", "-"),
    ("OPTIONS", b"OPTIONS", b"/a", b"", b"", b"", "-"),
    ("DELETE", b"DELETE", b"/a", b"", b"", b"", "-"),
    ("POST nothing", b"POST", b"/a", b"Content-Length: 0\r\n", b"", b"", "-"),
    ("POST one byte", b"POST", b"/a", b"Content-Length: 1\r\n", b"x", b"x", "-"),
    ("PUT 70 KB", b"PUT", b"/a", b"Content-Length: 70000\r\n", BODY, BODY, "-"),
    ("POST that looks like a request", b"POST", b"/a", b"Content-Length: %d\r\n" % len(HIDDEN), HIDDEN, HIDDEN, "-"),
    ("chunked nothing", b"POST", b"/a", b"Transfer-Encoding: chunked\r\n", b"0\r\n\r\n", b"", "-"),
    ("chunked 70 KB", b"POST", b"/a", b"Transfer-Encoding: chunked\r\n", chunks(BODY, 9000), BODY, "-"),
    ("chunked, looks like a request", b"POST", b"/a", b"Transfer-Encoding: chunked\r\n", chunks(HIDDEN, 7), HIDDEN, "-"),
    ("chunk extension", b"POST", b"/a", b"Transfer-Encoding: chunked\r\n", chunks(b"hello", 2, extension=b";a=b"), b"hello", "-"),
    ("trailer", b"POST", b"/a", b"Transfer-Encoding: chunked\r\nTrailer: X-Note\r\n",
     chunks(b"hello", 5, b"0\r\nX-Note: end\r\n\r\n"), b"hello", "end"),
    ("no content", b"GET", b"/none", b"", b"", b"", "-"),
    ("large reply", b"GET", b"/large", b"", b"", b"", "-"),
    ("streamed reply", b"GET", b"/stream", b"", b"", b"", "-"),
]
CL, TE = b"Content-Length: %d\r\n", b"Transfer-Encoding: chunked\r\n"
N = len(HIDDEN)


def post(fields, content):
    return b"POST /attack HTTP/1.1\r\n" + HOST + fields + b"\r\n" + content


# Each carries HIDDEN where a reader with a different view of the framing would
# find a request. A proxy may refuse it, or forward it in a form it chose.
ATTACKS = {
    "length then chunked": post(CL % (5 + N) + TE, b"0\r\n\r\n" + HIDDEN),
    "chunked then length": post(TE + CL % 4, b"%x\r\n%s\r\n0\r\n\r\n" % (N, HIDDEN)),
    "two lengths, short first": post(CL % 0 + CL % N, HIDDEN),
    "two lengths, long first": post(CL % N + CL % 0, HIDDEN),
    "length list": post(b"Content-Length: 0, %d\r\n" % N, HIDDEN),
    "signed length": post(b"Content-Length: +%d\r\n" % N, HIDDEN),
    "length with a space inside": post(b"Content-Length: 0 %d\r\n" % N, HIDDEN),
    "length before the colon space": post(b"Content-Length : %d\r\n" % N, HIDDEN),
    "huge length": post(b"Content-Length: 99999999999999999999999\r\n", HIDDEN),
    "chunked spelled xchunked": post(b"Transfer-Encoding: xchunked\r\n" + CL % (5 + N), b"0\r\n\r\n" + HIDDEN),
    "identity, chunked": post(b"Transfer-Encoding: identity, chunked\r\n" + CL % (5 + N), b"0\r\n\r\n" + HIDDEN),
    "chunked, identity": post(b"Transfer-Encoding: chunked, identity\r\n" + CL % (5 + N), b"0\r\n\r\n" + HIDDEN),
    "chunked twice": post(TE + TE + CL % (5 + N), b"0\r\n\r\n" + HIDDEN),
    "tab before chunked": post(b"Transfer-Encoding:\tchunked\r\n" + CL % (5 + N), b"0\r\n\r\n" + HIDDEN),
    "vertical tab before chunked": post(b"Transfer-Encoding: \x0bchunked\r\n" + CL % (5 + N), b"0\r\n\r\n" + HIDDEN),
    "space before the colon": post(b"Transfer-Encoding : chunked\r\n" + CL % (5 + N), b"0\r\n\r\n" + HIDDEN),
    "folded chunked": post(b"Transfer-Encoding:\r\n chunked\r\n" + CL % (5 + N), b"0\r\n\r\n" + HIDDEN),
    "underscore name": post(b"Transfer_Encoding: chunked\r\n" + CL % (5 + N), b"0\r\n\r\n" + HIDDEN),
    "bare LF hides chunked": post(b"X: y\nTransfer-Encoding: chunked\r\n" + CL % (5 + N), b"0\r\n\r\n" + HIDDEN),
    "bare CR hides chunked": post(b"X: y\rTransfer-Encoding: chunked\r\n" + CL % (5 + N), b"0\r\n\r\n" + HIDDEN),
    "NUL in chunked": post(b"Transfer-Encoding: chunked\x00\r\n" + CL % (5 + N), b"0\r\n\r\n" + HIDDEN),
    "HTTP/1.0 with chunked": b"POST /attack HTTP/1.0\r\n" + HOST + b"Connection: keep-alive\r\n" + TE + CL % (5 + N) + b"\r\n0\r\n\r\n" + HIDDEN,
    "GET with a length": b"GET /attack HTTP/1.1\r\n" + HOST + CL % N + b"\r\n" + HIDDEN,
    "length named hop-by-hop": post(b"Connection: Content-Length\r\n" + CL % N, HIDDEN),
    "chunked named hop-by-hop": post(b"Connection: Transfer-Encoding\r\n" + TE, chunks(HIDDEN, N)),
    "chunk size in 65 bits": post(TE, b"10000000000000000\r\n" + HIDDEN + b"\r\n0\r\n\r\n"),
    "chunk size with 0x": post(TE, b"0x%x\r\n%s\r\n0\r\n\r\n" % (N, HIDDEN)),
    "chunk size with a sign": post(TE, b"-%x\r\n%s\r\n0\r\n\r\n" % (N, HIDDEN)),
    "chunk ends in bare LF": post(TE, b"%x\n%s\r\n0\r\n\r\n" % (N, HIDDEN)),
    "LF inside a chunk extension": post(TE, b"2;\nxx\r\n%x\r\n0\r\n\r\n%s\r\n0\r\n\r\n" % (N + 5, HIDDEN)),
    "chunk without its CRLF": post(TE, b"1\r\nx0\r\n\r\n" + HIDDEN),
    "chunk data too long": post(TE, b"1\r\nxyz\r\n0\r\n\r\n" + HIDDEN),
    "trailer holds a length": post(TE, b"0\r\nContent-Length: %d\r\n\r\n" % N),
    "Expect with a hidden body": post(b"Expect: 100-continue\r\n" + CL % N, HIDDEN),
    "Expect twice": post(b"Expect: 100-continue\r\nExpect: x\r\n" + CL % N, HIDDEN),
    "HEAD with a body": b"HEAD /attack HTTP/1.1\r\n" + HOST + CL % N + b"\r\n" + HIDDEN,
    "absolute target, other host": b"POST http://b/attack HTTP/1.1\r\n" + HOST + CL % N + b"\r\n" + HIDDEN,
}


def start_proxy(name, folder, origin, tools, mark=True):
    port = free_port()
    if name == "go":
        return port, [str(folder / "goproxy"), f"127.0.0.1:{port}", f"127.0.0.1:{origin}"]
    text = {"nginx": NGINX, "haproxy": HAPROXY, "apache": APACHE}[name].format(dir=folder, port=port, origin=origin)
    if not mark:
        # Apache would otherwise extend the address that marks our requests.
        for line, other in (("proxy_set_header X-Proxied 1;", ""), ("http-request set-header X-Proxied 1", ""),
                            ("RequestHeader set X-Proxied 1", "ProxyAddHeaders Off")):
            text = text.replace(line, other)
    config = folder / "proxy.conf"
    config.write_text(text)
    return port, {"nginx": [tools["nginx"], "-p", str(folder), "-c", str(config)],
                  "haproxy": [tools["haproxy"], "-f", str(config)],
                  "apache": [tools["apache"], "-DFOREGROUND", "-f", str(config)]}[name]


def wait_for(port, child, name):
    for _ in range(500):
        if child.poll() is not None:
            raise RuntimeError(f"{name} exited {child.returncode}")
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return
        except OSError:
            time.sleep(.02)
    raise RuntimeError(f"{name} is not listening")


@contextmanager
def running(server, command, proxy, tools, *options, behind=None):
    """Start a server, a relay and a proxy. Give their two ports and the relay.
    With `behind`, that proxy stands between the relay and the server, and adds no field."""
    children = []
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        folder.chmod(0o755)
        if proxy == "go":
            shutil.copy(tools["go"], folder / "goproxy")
        try:
            backend = free_port()
            children.append(subprocess.Popen([*command, str(backend), *options], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True))
            wait_for(backend, children[-1], server)
            origin = backend
            if behind:
                (folder / "inner").mkdir(mode=0o755)
                origin, start = start_proxy(behind, folder / "inner", backend, tools, mark=False)
                children.append(subprocess.Popen(start, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True))
                wait_for(origin, children[-1], behind)
            relay = Relay(origin)
            if proxy in OURS:
                # Eight connections, ten seconds for one exchange, ten seconds for a place.
                children.append(subprocess.Popen([*OURS[proxy], "--proxy", str(relay.port), "8", "10000", "10000"],
                                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True))
                port = int(children[-1].stdout.readline())
            else:
                port, start = start_proxy(proxy, folder, relay.port, tools)
                children.append(subprocess.Popen(start, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True))
            wait_for(port, children[-1], proxy)
            yield backend, port, relay
        finally:
            for child in reversed(children):
                child.terminate()
            for child in children:
                try:
                    child.wait(5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def pair(server, command, proxy, tools, behind=None):
    rows = []
    with running(server, command, proxy, tools, behind=behind) as (backend, port, relay):
        def handled():
            time.sleep(.05)
            return exchange(backend, b"GET /log HTTP/1.1\r\n" + HOST + b"\r\n")[2].decode().splitlines()

        def row(group, name, result, detail=""):
            rows.append({"server": f"{behind}, then {server}" if behind else server, "proxy": proxy, "group": group, "case": name, "result": result, "detail": detail})

        for name, method, target, fields, wire, content, note in ORDINARY:
            for again in range(2):
                line = f"{method.decode()} {target.decode()} {len(content)} {checksum(content)} {note}"
                wanted = {b"/large": b"l" * 300000, b"/stream": b"s" * 300000, b"/none": b""}.get(target, line.encode())
                try:
                    status, seen, body = exchange(port, b"%s %s HTTP/1.1\r\n%s%s\r\n%s" % (method, target, HOST, fields, wire), method)
                    got = handled()
                    if method == b"HEAD":
                        body = wanted if int(seen.get(b"content-length", b"-1")) == len(wanted) else b"wrong length"
                    problem = ("" if got == [line + " proxied"] and body == wanted and status == (204 if target == b"/none" else 200)
                               else f"status {status}, handler saw {got}, expected {line}")
                except (OSError, EOFError, AssertionError) as error:
                    problem = f"{error!r}, handler saw {handled()}"
            if problem:
                row("ordinary", name, "differs", problem)
            else:
                row("ordinary", name, "same")
        request = b"POST /a HTTP/1.1\r\n" + HOST + b"Expect: 100-continue\r\nContent-Length: 5\r\n\r\n"
        status, _, body = exchange(port, request, b"POST", later=b"hello")
        fine = status == 200 and body == b"POST /a 5 %d -" % checksum(b"hello")
        row("ordinary", "Expect", "same" if fine else "differs", "" if fine else f"{status} {body[:80]}")
        handled()
        requests = 2 * len(ORDINARY) + 1
        row("reuse", "connections", "reused" if relay.connections < requests else "never reused",
            f"{requests} requests on {relay.connections} connections")

        for name, attack in ATTACKS.items():
            try:
                status = exchange(port, attack, attack.split(b" ")[0], wait=.7, linger=.2)[0]
            except (OSError, EOFError):
                status = "none"
            probes = []
            for number in range(3):
                target = b"/probe-%d" % number
                try:
                    body = exchange(port, b"GET %s HTTP/1.1\r\n%s\r\n" % (target, HOST), wait=5)[2]
                    if body != b"GET %s 0 0 -" % target:
                        probes.append(f"probe {number} got {body[:60]}")
                except (OSError, EOFError) as error:
                    probes.append(f"probe {number} got {error!r}")
            log = handled()
            own = [line for line in log if line.endswith(" own")]
            served = [line for line in log if "/attack" in line]
            split = [line for line in log if "/hidden" in line]
            if own:
                row("attack", name, "SMUGGLED", f"{own}")
            elif probes:
                row("attack", name, "PROBE", "; ".join(probes))
            elif split:
                row("attack", name, "split by the proxy", f"client got {status}, handler saw {log}")
            else:
                row("attack", name, "forwarded" if served else "not handled", f"client got {status}" + (f", handler saw {served}" if served else ""))
        return rows


def direct(server, command):
    """The same bytes with no proxy. The server must answer once, and either
    close or read everything as one request."""
    rows, port = [], free_port()
    child = subprocess.Popen([*command, str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        wait_for(port, child, server)
        for name, attack in ATTACKS.items():
            data, end = b"", "open"
            with socket.create_connection(("127.0.0.1", port), 2) as peer:
                peer.settimeout(.4)
                peer.sendall(attack)
                try:
                    while part := peer.recv(65536):
                        data += part
                    end = "closed"
                except TimeoutError:
                    pass
                except ConnectionResetError:
                    end = "reset"
            log = exchange(port, b"GET /log HTTP/1.1\r\n" + HOST + b"\r\n")[2].decode().splitlines()
            status = [line[9:12].decode() for line in data.split(b"\r\n") if line.startswith(b"HTTP/1.1 ")]
            whole = len(log) == 1 and "/attack" in log[0]
            result = ("SMUGGLED" if any("/hidden" in line for line in log) else "one request" if whole
                      else "refused" if not log and end != "open" else "UNCLEAR")
            rows.append({"server": server, "proxy": "none", "group": "attack", "case": name, "result": result,
                         "detail": f"{' '.join(status)} {end}"})
        return rows
    finally:
        child.kill()
        child.wait()


def prepare(nginx, folder, ours=False):
    tools = {"nginx": nginx, "haproxy": shutil.which("haproxy"), "apache": shutil.which("apache2"), "go": folder / "goproxy"}
    missing = [name for name in ("nginx", "haproxy", "apache") if not tools[name]]
    if missing:
        raise SystemExit(f"missing: {', '.join(missing)}")
    subprocess.run(["go", "build", "-o", str(tools["go"]), str(HERE / ("origin.go" if ours else "proxy.go"))], check=True)
    return tools


def run_all(commands, tools, proxies=PROXIES):
    with ThreadPoolExecutor(8) as pool:
        jobs = [pool.submit(pair, server, command, proxy, tools) for server, command in commands.items() for proxy in proxies]
        jobs += [pool.submit(direct, server, command) for server, command in commands.items()]
        return [row for job in jobs for row in job.result()]


def run_ours(tools, ours=tuple(OURS), servers=SERVERS):
    """Our proxies in front of our servers, of Go and Kestrel, and of three other proxies."""
    others = {"Go": [str(tools["go"])], "Kestrel": ["dotnet", str(HERE / "kestrel/bin/Release/net11.0/Kestrel.dll")]}
    with ThreadPoolExecutor(8) as pool:
        jobs = [pool.submit(pair, server, command, proxy, tools) for server, command in {**servers, **others}.items() for proxy in ours]
        jobs += [pool.submit(pair, "C#", servers["C#"], proxy, tools, behind) for behind in PROXIES[:3] for proxy in ours]
        return [row for job in jobs for row in job.result()]


def failed(row):
    # Our proxies never read one request as two. Go does.
    return (row["result"] in ("SMUGGLED", "PROBE", "UNCLEAR", "never reused")
            or row["result"] == "split by the proxy" and row["proxy"] in OURS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--nginx", default=shutil.which("nginx"))
    parser.add_argument("--csv", default="proxies.csv")
    parser.add_argument("--ours", action="store_true", help="the proxies of this repository in front of all servers")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        tools = prepare(args.nginx, Path(tmp), args.ours)
        rows = run_ours(tools) if args.ours else run_all(SERVERS, tools)
    with open(args.csv, "w", newline="") as file:
        writer = csv.DictWriter(file, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        if row["result"] == "differs" or failed(row) or row["group"] == "reuse":
            print(*row.values(), sep=" | ")
    sys.exit(any(failed(row) for row in rows))
