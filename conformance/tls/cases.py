"""What a server does with TLS, and what an HTTP/1.1 client must make of it.

`expect` is one of
    whole    the client sends its request and gets the whole reply
    refused  the client sends no request at all
    cut      the client may have part of a reply and must not call it whole
"""
from dataclasses import dataclass

RFC9110 = "https://www.rfc-editor.org/rfc/rfc9110#section-"
RFC9112 = "https://www.rfc-editor.org/rfc/rfc9112#section-"
RFC9325 = "https://www.rfc-editor.org/rfc/rfc9325#section-"
RFC5280 = "https://www.rfc-editor.org/rfc/rfc5280#section-"
RFC7301 = "https://www.rfc-editor.org/rfc/rfc7301#section-"
RFC9525 = "https://www.rfc-editor.org/rfc/rfc9525#section-"
OURS = "spec/TLS.md"


@dataclass(frozen=True)
class Case:
    name: str
    expect: str
    source: str
    certificate: str = "good"
    chain: tuple = ()               # sent after the certificate
    host: str = "origin.test"       # the name in the URL. The connection always goes to 127.0.0.1
    version: str = ""               # "1.1", "1.2", "1.3", or what both prefer
    ciphers: str = ""               # for versions up to 1.2
    alpn: tuple = ("http/1.1",)     # what the server would take, best first
    step: int = 0                   # send the server's bytes in pieces of this many
    stop: str = ""                  # "stall" or "reset" at `at`
    at: str = ""                    # "hello": before the first byte, "flight": in the middle of the first answer
    framing: str = "length"         # or "close": the reply ends with the connection
    ending: str = "message"         # or "cut": the connection ends without the close message
    body: int = 5000                # bytes of content sent. A length of 5000 is always declared


CASES = [
    # Who is it?
    Case("a good certificate", "whole", RFC9110 + "4.3.4"),
    Case("a good RSA certificate", "whole", RFC9110 + "4.3.4", "good_rsa"),
    Case("a certificate in the middle is sent", "whole", RFC5280 + "6", "below_middle", ("middle",)),
    Case("a certificate in the middle is missing", "refused", RFC5280 + "6", "below_middle"),
    Case("one label for a wildcard", "whole", RFC9525 + "6.3", "wildcard", host="www.origin.test"),
    Case("two labels for a wildcard", "refused", RFC9525 + "6.3", "wildcard", host="a.www.origin.test"),
    Case("no label for a wildcard", "refused", RFC9525 + "6.3", "wildcard"),
    Case("the name in another case", "whole", RFC9525 + "6.3", host="ORIGIN.test"),
    Case("another name", "refused", RFC9110 + "4.3.4", "other_name"),
    Case("the name is only in the subject", "refused", RFC9110 + "4.3.4", "subject_only"),
    Case("an address", "whole", RFC9110 + "4.3.5", "address", host="127.0.0.1"),
    Case("an address that the certificate lacks", "refused", RFC9110 + "4.3.5", host="127.0.0.1"),
    Case("an address written as a name", "refused", RFC9110 + "4.3.5", "address_as_name", host="127.0.0.1"),
    Case("expired", "refused", RFC5280 + "6.1.3", "expired"),
    Case("not yet valid", "refused", RFC5280 + "6.1.3", "not_yet"),
    Case("an unknown issuer", "refused", RFC5280 + "6.1.3", "by_a_stranger"),
    Case("an unknown issuer that comes along", "refused", RFC5280 + "6.1.1", "by_a_stranger", ("stranger",)),
    Case("its own issuer", "refused", RFC5280 + "6.1.3", "own_issuer"),
    Case("signed by a certificate that may not sign", "refused", RFC5280 + "6.1.4", "below_a_leaf", ("good",)),
    Case("outside what its issuer may name", "refused", RFC5280 + "6.1.4", "outside_constraint", ("only_example",)),
    Case("a certificate for clients", "refused", RFC5280 + "4.2.1.12", "for_clients"),
    Case("an RSA key of 1024 bits", "refused", RFC9325 + "4.5", "weak_key"),
    # What do they speak?
    Case("only TLS 1.3", "whole", RFC9325 + "3.1.1", version="1.3"),
    Case("only TLS 1.2", "whole", RFC9325 + "3.1.1", version="1.2"),
    Case("only TLS 1.1", "refused", RFC9325 + "3.1.1", version="1.1", ciphers="ALL:@SECLEVEL=0"),
    Case("only CBC", "refused", RFC9325 + "4.2", version="1.2", ciphers="ECDHE-ECDSA-AES128-SHA256:ECDHE-ECDSA-AES128-SHA"),
    Case("only a key exchange without forward secrecy", "refused", RFC9325 + "4.1", "good_rsa", version="1.2", ciphers="AES128-GCM-SHA256"),
    Case("a server that would rather speak HTTP/2", "whole", RFC7301 + "3.2", alpn=("h2", "http/1.1")),
    Case("a server without ALPN", "whole", RFC7301 + "3.1", alpn=()),
    # How does it arrive?
    Case("every byte alone, TLS 1.3", "whole", RFC9112 + "2.2", version="1.3", step=1),
    Case("every byte alone, TLS 1.2", "whole", RFC9112 + "2.2", version="1.2", step=1),
    Case("silence instead of a handshake", "refused", OURS, stop="stall", at="hello"),
    Case("silence in the middle of the handshake", "refused", OURS, stop="stall", at="flight"),
    Case("a reset instead of a handshake", "refused", OURS, stop="reset", at="hello"),
    Case("a reset in the middle of the handshake", "refused", OURS, stop="reset", at="flight"),
    # How does it end?
    Case("the end is the length, and the close message comes", "whole", RFC9112 + "9.8"),
    Case("the end is the length, and the connection is cut after it", "whole", RFC9112 + "9.8", ending="cut"),
    Case("cut before the length is reached", "cut", RFC9112 + "9.8", ending="cut", body=3000),
    Case("the close message before the length is reached", "cut", RFC9112 + "8", body=3000),
    Case("the end is the close message", "whole", RFC9112 + "9.8", framing="close"),
    Case("the end is the close message, TLS 1.2", "whole", RFC9112 + "9.8", framing="close", version="1.2"),
    Case("cut where the close message belongs", "cut", RFC9112 + "9.8", framing="close", ending="cut"),
    Case("cut where the close message belongs, TLS 1.2", "cut", RFC9112 + "9.8", framing="close", ending="cut", version="1.2"),
]
