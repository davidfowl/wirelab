"""Both sides must stop parsing HTTP at the handoff boundary."""
import select
import socket
import subprocess
from tests.direct_checks import DIRECT
from tests.interop import server, handoff
from tests.client.responses import DIRECT_CLIENTS, ADDR
from http.client import parse_headers

DATA=b"HTTP/1.1 204 No Content\r\n\r\n"+bytes(range(256))*1024
PREFIX=b"\x00\xffGET /health HTTP/1.1\r\nHost: x\r\n\r\n"
SWITCH=b"HTTP/1.1 101 Switching Protocols\r\n"
UPGRADE=b"Connection: keep-alive, UpGrAdE\r\nUpgrade: fixture/1\r\n"
HINT=b"HTTP/1.1 103 Early Hints\r\n\r\n"
GET=b"GET /handoff HTTP/1.1\r\nHost: localhost\r\n"

def matrix(port):
    for cmd in DIRECT_CLIENTS:
        for kind in ("upgrade","connect"):
            p=subprocess.run(cmd+["handoff",kind,str(port)],input=DATA,capture_output=True,timeout=9)
            assert p.returncode==0 and p.stdout==DATA,(cmd,port,kind,p.returncode,len(p.stdout),p.stderr[:300])
        print(port,cmd,"passed both handoffs and 256 KiB binary echo")

def request_cases(port):
    connect=f"CONNECT localhost:{port} HTTP/1.1\r\nHost: localhost:{port}\r\n".encode()
    for wire in [GET+UPGRADE.replace(b"fixture/1",b"other, fixture/1"),connect,connect+UPGRADE]:
        with socket.create_connection(("127.0.0.1",port),timeout=5) as s, s.makefile("rb") as r:
            s.sendall(wire+b"\r")
            assert not select.select([s],[],[],0.08)[0], "server switched on CR"
            s.sendall(b"\n"+PREFIX)
            status=r.readline()
            assert status.startswith(b"HTTP/1.1 101 " if wire.startswith(GET) else b"HTTP/1.1 200 "),status
            fields=parse_headers(r)
            assert not {"content-length","transfer-encoding"}.intersection(k.lower() for k in fields)
            if wire.startswith(GET):
                assert fields["Upgrade"]=="fixture/1" and fields["Connection"].lower()=="upgrade"
            else:
                assert "Upgrade" not in fields and fields.get("Connection","").lower()!="upgrade"
            assert r.read(len(PREFIX))==PREFIX
    for wire in [GET+b"Upgrade: fixture/1\r\n",GET+b"Connection: Upgrade\r\n",
                 GET+UPGRADE.replace(b"fixture/1",b"fixture/2"),GET+UPGRADE+b"Connection: close\r\n",
                 GET+UPGRADE+b"Expect: 100-continue\r\nContent-Length: 3\r\n",
                 connect+b"Content-Length: 4\r\n",connect+b"Transfer-Encoding: chunked\r\n",
                 connect.replace(b"Host: localhost:",b"Host: other:"),
                 b"CONNECT other:1234 HTTP/1.1\r\nHost: other:1234\r\n"]:
        with socket.create_connection(("127.0.0.1",port),timeout=5) as s, s.makefile("rb") as r:
            s.sendall(wire+b"\r\n")
            status=r.readline()
            assert status.startswith(b"HTTP/1.1 4"),(port,status,wire)
            assert parse_headers(r)["Connection"].lower()=="close"
            assert not r.read(1)
    print(port,"accepted list negotiation, chose CONNECT on dual proposals and refused nine ineligible requests")

def scripted(listener,cmd,kind,wire,ok,step=8192):
    port=str(listener.getsockname()[1])
    with subprocess.Popen(cmd+["handoff",kind,port],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
        try:
            p.stdin.write(b"abc")
            p.stdin.close()
            p.stdin=None
            with listener.accept()[0] as s, s.makefile("rb") as r:
                s.settimeout(5)
                line=r.readline()
                assert line==(f"CONNECT localhost:{port} HTTP/1.1\r\n".encode() if kind=="connect" else b"GET /handoff HTTP/1.1\r\n"),line
                fields=parse_headers(r)
                assert fields["Host"]==f"localhost:{port}" and "Content-Length" not in fields and "Transfer-Encoding" not in fields
                if kind=="upgrade":
                    assert fields["Connection"].lower()=="upgrade" and fields["Upgrade"]=="fixture/1"
                reply=HINT+wire+b"\r\n"+PREFIX
                if ok and step==1:
                    head=reply[:-len(PREFIX)-1]
                    for byte in head: s.sendall(bytes([byte]))
                    assert not select.select([s],[],[],0.08)[0], "client switched on CR"
                    s.sendall(b"\n"+PREFIX)
                else:
                    for i in range(0,len(reply),step): s.sendall(reply[i:i+step])
                if ok:
                    assert r.read()==b"abc"
                    s.sendall(DATA[:1024])
                    s.shutdown(socket.SHUT_WR)
                else:
                    try: assert r.read(1)==b""
                    except ConnectionResetError: pass
                out,err=p.communicate(timeout=6)
                assert p.returncode==(0 if ok else 1) and out==(PREFIX+DATA[:1024] if ok else b""),(cmd,kind,wire,p.returncode,out[:80],err[:200])
        finally:
            if p.poll() is None: p.kill()

if __name__=="__main__":
    for cmd,port in DIRECT:
        with server(cmd,port):
            handoff(port,True)
            handoff(port,False)
            request_cases(port)
            matrix(port)
    with socket.create_server(ADDR) as listener:
        listener.settimeout(6)
        for cmd in DIRECT_CLIENTS:
            for width in (8192,1):
                scripted(listener,cmd,"upgrade",SWITCH+UPGRADE,True,width)
                scripted(listener,cmd,"connect",b"HTTP/1.1 201 Created\r\nContent-Length: 99\r\nTransfer-Encoding: chunked\r\n",True,width)
            scripted(listener,cmd,"upgrade",SWITCH.replace(b"1.1",b"1.2")+UPGRADE,True,1)
            scripted(listener,cmd,"connect",b"HTTP/1.9 200 OK\r\n",True,1)
            scripted(listener,cmd,"upgrade",SWITCH.replace(b"1.1",b"2.0")+UPGRADE,False)
            scripted(listener,cmd,"connect",b"HTTP/1.0 200 OK\r\n",True,1)
            scripted(listener,cmd,"upgrade",SWITCH.replace(b"1.1",b"1.0")+UPGRADE,False)
            for bad in [SWITCH,SWITCH+b"Upgrade: fixture/1\r\n",SWITCH+UPGRADE.replace(b"fixture/1",b"fixture/2"),
                        SWITCH+UPGRADE+b"Upgrade: fixture/1\r\n",SWITCH+UPGRADE+b"Content-Length: 0\r\n",
                        b"HTTP/1.1 200 OK\r\n"]:
                scripted(listener,cmd,"upgrade",bad,False)
            for bad in [SWITCH+UPGRADE,b"HTTP/1.1 403 Forbidden\r\n"]:
                scripted(listener,cmd,"connect",bad,False)
            print(cmd,"preserved opaque response suffixes and refused ten invalid or unsupported handoffs")
