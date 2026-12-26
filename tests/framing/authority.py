"""Local authority selection checks derived from RFC 9112 §3.2."""
from http.client import HTTPResponse
from socket import create_connection

def check_authority(port, *, direct=False):
    cases = [
        ("GET /authority HTTP/1.1", ["alpha.test"], 200, b"alpha.test"),
        ("GET /authority?q=1 HTTP/1.1", ["[2001:db8::1]:8080"], 200, b"[2001:db8::1]:8080"),
        ("GET http://alpha.test/authority HTTP/1.1", ["unused.test"], 200, b"alpha.test"),
        ("GET http://beta.test:8088/authority?q=1 HTTP/1.1", ["unused.test"], 200, b"beta.test:8088"),
        ("GET http://[2001:db8::1]:8080/authority HTTP/1.1", ["unused.test"], 200, b"[2001:db8::1]:8080"),
        ("OPTIONS * HTTP/1.1", ["localhost"], 204, b""),
        ("GET /authority HTTP/1.1", [], 400, None),
        ("GET /authority HTTP/1.1", ["alpha.test","beta.test"], 400, None),
    ]
    if direct:
        cases.extend([
            ("GET HtTp://A%2Fb:00443/authority?x=/? HTTP/1.1", ["ignored"],200,b"A%2Fb:00443"),
            # RFC 9110 §7.4. No https resource over cleartext, and only after
            # the rest of the head is valid (spec/TARGETS.md, #135).
            ("GET HtTpS://A%2Fb:00443/authority?x=/? HTTP/1.1", ["ignored"],421,b""),
            ("HEAD https://abc/health HTTP/1.1", ["abc"],421,b""),
            ("POST https://abc/echo HTTP/1.1", ["abc"],421,b""),
            ("GET https://abc/handoff HTTP/1.1", ["abc"],421,b""),
            ("GET https://abc/authority HTTP/1.1", [],400,None),
            ("GET https://abc/authority HTTP/1.1", ["a","b"],400,None),
            ("GET http://abc?x HTTP/1.1", ["ignored"],404,b""),
            ("GET /authority%3Fx HTTP/1.1", ["abc"],404,b""),
            ("GET /authority?x=%23 HTTP/1.1", ["abc"],200,b"abc"),
            ("GET /authority HTTP/1.1", ["[::ffff:192.0.2.1]"],200,b"[::ffff:192.0.2.1]"),
            ("GET /authority HTTP/1.1", ["[::]:65535"],200,b"[::]:65535"),
            ("GET /authority HTTP/1.1", ["[1:2:3:4:5:6:7:8]"],200,b"[1:2:3:4:5:6:7:8]"),
            ("CONNECT abc HTTP/1.1", ["abc"],400,None),
            ("CONNECT /health HTTP/1.1", ["abc"],400,None),
        ])
        for target in ["*", "host:80", "/a%", "/a%2", "/a%zx", "/authority?x=%",
                       "/a#b", "/a\\b", "/[x]", "http:///authority", "http://@a/authority",
                       "http://a:65536/authority", "https://[x]/authority", "http://a%zz/"]:
            cases.append((f"GET {target} HTTP/1.1", ["unused"],400,None))
        for hosts in [[],["a","a"],["a","b"],[""],["a,b"],["a:65536"],["bad%"],
                      ["[1::2::3]"],["[1:2:3:4:5:6:7:8::]"],["[::1]x"],["[::1%1]"],
                      ["[::ffff:256.0.0.1]"],["[::ffff:01.0.0.1]"],["[1:2:3:4:5:6:7]"]]:
            cases.append(("GET http://good/authority HTTP/1.1",hosts,400,None))
        for host in ("a:", "[::1]:", "[v0.!]", "[Vf.x,y:z]:", "[v1..]:00443",
                     "[v0123456789aBcDeF.!$&'()*+,;=-._~AbCdEfGhIjKlMnOpQrStUvWxYz0123456789:]"):
            cases.append(("GET /authority HTTP/1.1",[host],200,host.encode()))
            cases.append((f"GET http://{host}/authority HTTP/1.1",["unused"],200,host.encode()))
            cases.append((f"GET https://{host}/authority HTTP/1.1",["unused"],421,b""))
        for host in ("[v.abc]", "[V0.]", "[v01]", "[v0.%20]", "[vG.x]", "[v1.a@b]",
                     "[v1.a]x", "[v1.a]:65536", "[v1.x]::", "[v1.a", "[]"):
            cases.append(("GET http://good/authority HTTP/1.1",[host],400,None))
            cases.append((f"GET http://{host}/authority HTTP/1.1",["good"],400,None))
        for target in ("a:", "[::1]:", "[v1.a]:", "[v1.a]", "[v1.a]:65536"):
            cases.append((f"CONNECT {target} HTTP/1.1",["good"],400,None))
        for hosts in ([],["a","a"],["[v1.]"]):
            cases.append(("CONNECT other:80 HTTP/1.1",hosts,400,None))
        cases.append(("CONNECT [v1.a]:80 HTTP/1.1",["[v1.a]:80"],403,None))
    for start,hosts,status,payload in cases:
        with create_connection(("127.0.0.1",port),timeout=6) as sock:
            wire = start+"\r\n"+"".join("Host: "+h+"\r\n" for h in hosts)+"Connection: close\r\n\r\n"
            sock.sendall(wire.encode("ascii"))
            with HTTPResponse(sock) as resp:
                resp.begin()
                got = resp.read()
                assert resp.version == 11 and resp.status == status, (port,start,hosts,resp.status)
                if payload is not None:
                    assert got == payload, (port,start,got)
                if start.startswith("OPTIONS"):
                    assert "GET" in resp.getheader("Allow","").split(", ")
    print(port, "passed",len(cases),"authority and target cases")
