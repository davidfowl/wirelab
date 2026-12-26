"""A one-request relay withholds one POST and one reply on purpose."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import socket
import subprocess

from .record import Recorder
from .replay import classify, require

WAIT = 15


def response(file, body):
    require(file.readline(512) == b"HTTP/1.1 200 OK\r\n", "expected status")
    lengths = []
    while (field := file.readline(512)) != b"\r\n":
        require(field.endswith(b"\r\n") and not field.lower().startswith(b"transfer-encoding:"), "framing")
        if field.lower().startswith(b"content-length:"):
            lengths.append(int(field.split(b":")[1]))
    require(lengths == [len(body)] and file.read(len(body)) == body, "wrong reply")


def relay(address, recorder, forward):
    with ExitStack() as stack:
        # The client cannot observe how far the relay got. Both see EOF.
        client, middle = socket.socketpair()
        for sock in (client, middle):
            stack.enter_context(sock)
            sock.settimeout(WAIT)
        upstream = stack.enter_context(socket.create_connection(address, timeout=WAIT))
        source = stack.enter_context(upstream.makefile("rb"))
        number = 1 + len(recorder.connections)
        recorder.connected(0, number)
        upstream.sendall(b"GET /?ready HTTP/1.1\r\nHost: a\r\n\r\n")
        response(source, b"o?ready0")
        recorder.first_reply(number, "o")
        post = recorder.begin(number)
        request = b"POST /?%d- HTTP/1.1\r\nHost: a\r\nContent-Length: 9000\r\n\r\n" % post + b"p" * 9000
        client.sendall(request)
        stream = stack.enter_context(middle.makefile("rb"))
        received = stream.read(len(request))
        require(received == request, "incomplete test request")
        if forward:
            upstream.sendall(received)
            response(source, b"o?%d-9000" % post)
        middle.shutdown(socket.SHUT_WR)
        require(client.recv(1) == b"", "client received a reply")
        recorder.end(post, None)


def control(command):
    rec = Recorder()
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.setblocking(False)
        fd = listener.fileno()
        address = listener.getsockname()
        rec.start("o")
        with subprocess.Popen([*command, str(address[1]), "o", str(fd), "receipts"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, pass_fds=(fd,)) as child:
            try:
                relay(address, rec, True)
                relay(address, rec, False)
                rec.stop()
                stdout, _ = child.communicate(timeout=WAIT)
                words = stdout.decode("ascii").split()
                require(child.returncode == 0 and words[:2] == ["Drained", "3"], "incomplete drain")
                rec.report("o", words[2:])
            finally:
                if child.poll() is None:
                    child.kill()
    data = dict(clients=1, **rec.data())
    results = classify(data)
    require(results == ["effect without reply", "before stop"], "did not distinguish the two EOFs")
    print("Relay withheld reply 1 and request 2. Client saw EOF twice. Only POST 1 was recorded.")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    binary = parser.parse_args().binary.resolve(strict=True)
    control(["dotnet", binary] if binary.suffix == ".dll" else [binary])
