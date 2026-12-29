"""Play the server of cases.py to an HTTP/1.1 client, and judge what the client does.

    python3 -m conformance.tls.run [--only WORDS] -- CLIENT...

The client is run once for each case as

    CLIENT... PORT HOST ROOTS SECONDS

It connects to 127.0.0.1:PORT, does a GET of https://HOST:PORT/ and trusts only the certificates
in the PEM file ROOTS. It has SECONDS for the handshake. Its last line of output is one of

    whole N     a reply of N bytes of content came to its end
    cut         a reply began or was due, and did not come to its end
    refused     it did not send the request

A client is not taken at its word: when it must refuse, the server also checks that no request
came. The server is the OpenSSL that Python was built with."""
import argparse
import warnings
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import socket
import ssl
import struct
import subprocess
import tempfile
import threading
import time

from conformance.tls.cases import CASES
from conformance.tls.certificates import make

warnings.filterwarnings("ignore", message=".*TLSv1_1.*")  # one case is a server that has nothing newer

LENGTH = 5000
CONTENT = bytes(i % 251 for i in range(LENGTH))
HANDSHAKE = 2.0             # what the client is told
PATIENCE = HANDSHAKE + 8.0  # when this program gives up on it
VERSIONS = {"1.1": ssl.TLSVersion.TLSv1_1, "1.2": ssl.TLSVersion.TLSv1_2, "1.3": ssl.TLSVersion.TLSv1_3}


class Peer:
    """One connection of one case, played from a thread."""

    def __init__(self, case, folder):
        self.case = case
        self.request = b""      # what came as application data
        self.names = []         # the server names that were asked for
        self.protocol = None
        self.trouble = ""
        self.context = context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        if case.ciphers:
            context.set_ciphers(case.ciphers)
        if case.certificate == "weak_key":
            context.set_ciphers("ALL:@SECLEVEL=0")
        if case.version:
            context.minimum_version = context.maximum_version = VERSIONS[case.version]
        if case.alpn:
            context.set_alpn_protocols(list(case.alpn))
        chain = folder / f"chain-{threading.get_ident()}.pem"
        chain.write_text("".join((folder / f"{name}.pem").read_text() for name in (case.certificate, *case.chain)))
        context.load_cert_chain(chain, folder / f"{case.certificate}.key")
        context.sni_callback = lambda _, name, __: self.names.append(name)
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.listener.settimeout(PATIENCE)
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self.play, daemon=True)
        self.thread.start()

    def play(self):
        try:
            peer, _ = self.listener.accept()
        except OSError:
            return
        finally:
            self.listener.close()
        with peer:
            peer.settimeout(PATIENCE)
            peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            try:
                self.converse(peer)
            except (OSError, ssl.SSLError) as error:
                self.trouble = f"{type(error).__name__}: {error}"

    def converse(self, peer):
        case = self.case
        incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        tls = self.context.wrap_bio(incoming, outgoing, server_side=True)

        def send():
            data = outgoing.read()
            step = case.step or len(data) or 1
            for i in range(0, len(data), step):
                peer.sendall(data[i:i + step])

        def drive(action):
            while True:
                try:
                    result = action()
                    send()
                    return result
                except ssl.SSLWantReadError:
                    if case.stop and case.at == "flight" and outgoing.pending:
                        data = outgoing.read()
                        peer.sendall(data[:len(data) // 2])
                        self.halt(peer)
                    send()
                    data = peer.recv(65536)
                    if not data:
                        raise ConnectionError("the client ended the connection") from None
                    incoming.write(data)
                except ssl.SSLError:
                    send()  # an alert says why
                    raise

        if case.stop and case.at == "hello":
            peer.recv(65536)
            self.halt(peer)
        drive(tls.do_handshake)
        self.protocol = tls.selected_alpn_protocol()
        while b"\r\n\r\n" not in self.request:
            data = drive(lambda: tls.read(65536))
            if not data:
                return
            self.request += data
        head = b"HTTP/1.1 200 OK\r\n"
        head += b"Content-Length: %d\r\n" % LENGTH if case.framing == "length" else b"Connection: close\r\n"
        drive(lambda: tls.write(head + b"\r\n" + CONTENT[:case.body]))
        if case.ending == "message":
            try:
                tls.unwrap()
            except ssl.SSLWantReadError:
                pass
            send()
        peer.shutdown(socket.SHUT_WR)
        # Read to the end, or a reset would take the reply away from the client.
        while peer.recv(65536):
            pass

    def halt(self, peer):
        if self.case.stop == "reset":
            peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            raise ConnectionError("reset on purpose")
        while peer.recv(65536):
            pass
        raise ConnectionError("silent on purpose")


def judge(case, client, folder):
    """What is wrong with the client in this case, or nothing."""
    peer = Peer(case, folder)
    started = time.monotonic()
    try:
        done = subprocess.run([*client, str(peer.port), case.host, str(folder / "root.pem"), str(HANDSHAKE)],
                              capture_output=True, text=True, timeout=PATIENCE)
    except subprocess.TimeoutExpired:
        return "it did not end"
    took = time.monotonic() - started
    peer.thread.join(PATIENCE)
    said = (done.stdout.strip().splitlines() or ["nothing"])[-1]
    detail = f"it said {said!r}" + (f" and {done.stderr.strip().splitlines()[-1]!r}" if done.stderr.strip() else "")
    if done.returncode:
        return f"it ended with {done.returncode}: {detail}"
    if said not in ("cut", "refused") and not said.startswith("whole "):
        return detail
    if case.expect == "refused":
        if peer.request:
            return f"it sent its request, and {detail}"
        if said != "refused":
            return detail
        if case.stop == "stall" and took > HANDSHAKE + 3:
            return f"it waited {took:.1f} s for a handshake that had {HANDSHAKE} s"
        return ""
    if not peer.request:
        return f"it sent no request ({peer.trouble}), and {detail}"
    if case.expect == "whole" and said != f"whole {case.body}":
        return detail
    if case.expect == "cut" and said != "cut":
        return f"part of a reply passed for a whole one: {detail}"
    # An address is not a name to ask for (RFC 6066 section 3).
    wanted = None if case.host[0].isdigit() else case.host.lower()
    asked = [name and name.lower() for name in peer.names]
    if asked != [wanted]:
        return f"it asked for {asked}, not for {wanted}"
    if case.alpn and peer.protocol != "http/1.1":
        return f"it agreed on {peer.protocol} and spoke HTTP/1.1"
    return ""


def check(client, only="", folder=None):
    """The complaints by case."""
    cases = [case for case in CASES if only in case.name]
    with tempfile.TemporaryDirectory() as made, ThreadPoolExecutor(min(8, 2 * (os.cpu_count() or 1))) as pool:
        folder = Path(folder) if folder else make(made)
        return dict(zip((case.name for case in cases), pool.map(lambda case: judge(case, client, folder), cases)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="")
    parser.add_argument("--json", action="store_true", help="print the complaints as JSON")
    parser.add_argument("client", nargs="+")
    args = parser.parse_args()
    found = check(args.client, args.only)
    if args.json:
        print(json.dumps(found, indent=1))
    else:
        for name, complaint in found.items():
            print(f"FAIL {name}: {complaint}" if complaint else f"ok   {name}")
    raise SystemExit(any(found.values()))


if __name__ == "__main__":
    main()
