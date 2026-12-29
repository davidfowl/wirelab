"""A client for run.py on Python's OpenSSL, and careless ones that run.py must catch.

    python3 conformance/tls/client.py [--careless HOW] PORT HOST ROOTS SECONDS"""
import re
import socket
import ssl
import sys

CARELESS = {
    "trust": "takes any certificate",
    "name": "does not look at the name",
    "old": "speaks TLS 1.1, and CBC and static RSA in TLS 1.2",
    "cut": "takes a cut connection for the end",
    "early": "calls a reply whole that is shorter than its length",
    "wait": "waits for a handshake without end",
    "silent": "sends no server name",
    "h2": "offers HTTP/2 and speaks HTTP/1.1",
    "hasty": "sends its request to a server that it then refuses",
}
SUITES = "ECDHE+AESGCM:ECDHE+CHACHA20"


def context(roots, how):
    made = ssl.create_default_context(cafile=roots)
    made.minimum_version = ssl.TLSVersion.TLSv1_2
    made.set_ciphers(SUITES)
    # A name in the subject alone is not a name (RFC 9110 section 4.3.4).
    made.hostname_checks_common_name = False
    made.set_alpn_protocols(["h2", "http/1.1"] if how == "h2" else ["http/1.1"])
    if how == "old":
        made.minimum_version = ssl.TLSVersion.TLSv1
        made.set_ciphers("ALL:@SECLEVEL=0")
    if how in ("name", "trust", "silent", "hasty"):
        made.check_hostname = False
    if how in ("trust", "hasty"):
        made.verify_mode = ssl.CERT_NONE
    return made


def get(port, host, roots, seconds, how=""):
    with socket.create_connection(("127.0.0.1", port), seconds) as plain:
        plain.settimeout(None if how == "wait" else seconds)
        try:
            tls = context(roots, how).wrap_socket(
                plain, server_hostname=None if how == "silent" else host, suppress_ragged_eofs=how == "cut")
        except (OSError, ssl.CertificateError) as error:
            print(error, file=sys.stderr)
            return "refused"
        with tls:
            tls.settimeout(seconds)
            data = b""
            try:
                tls.sendall(b"GET / HTTP/1.1\r\nHost: %s:%d\r\nConnection: close\r\n\r\n" % (host.encode(), port))
                if how == "hasty":
                    return "refused"
                while piece := tls.recv(65536):
                    data += piece
                    if whole(data):
                        break
            except OSError as error:
                print(error, file=sys.stderr)
                # The length may have been reached before the cut.
                return f"whole {length(data)}" if whole(data) else "cut"
            body = data.partition(b"\r\n\r\n")[2]
            if length(data) is None or whole(data) or how == "early":
                return f"whole {len(body)}"
            return "cut"


def length(data):
    found = re.search(rb"(?i)\r\ncontent-length: (\d+)", data.partition(b"\r\n\r\n")[0])
    return int(found[1]) if found else None


def whole(data):
    head, end, body = data.partition(b"\r\n\r\n")
    return bool(end) and length(data) is not None and len(body) >= length(data)


if __name__ == "__main__":
    args = sys.argv[1:]
    how = ""
    if args[0] == "--careless":
        how, args = args[1], args[2:]
        if how not in CARELESS:
            sys.exit(f"careless in one of these ways: {', '.join(CARELESS)}")
    print(get(int(args[0]), args[1], args[2], float(args[3]), how))
