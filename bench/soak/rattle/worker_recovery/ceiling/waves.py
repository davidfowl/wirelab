"""Resident memory after each wave of 4 MiB uploads, and after a rest.

From the repository root, with the native hosts built:
python3 tools/netns.py python3 -m bench.soak.rattle.worker_recovery.ceiling.waves 200 fresh Rattle:8:8
An engine is NAME:WORKERS:UPLOADS_AT_ONCE. `same` keeps the connections."""
import socket,subprocess,sys,threading,time
from pathlib import Path
from bench.scale.run import command
from comparison.boundary.run import PORTS,programs
WAVES=int(sys.argv[1]);SIZE=4194304;BODY=b"x"*SIZE;FRESH=sys.argv[2]=="fresh"
def rss(pid):
    v={l.split(":")[0]:l.split()[1] for l in Path(f"/proc/{pid}/status").read_text().splitlines() if l.startswith(("VmRSS","VmHWM"))}
    return int(v["VmRSS"]),int(v["VmHWM"])
def put(s,k,body):
    s.sendall(b"PUT /k%d HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n"%(k,len(body))+body)
    b=b""
    while b"\r\n\r\n" not in b:
        d=s.recv(4096);assert d,(k,b);b+=d
    assert b[9:10]==b"2",b[:80]
cmds=programs(Path("/tmp"))
for eng in sys.argv[3:]:
    eng,work,N=eng.split(":");N=int(N)
    p=subprocess.Popen((lambda c:c[:2]+[work]+c[3:])(command(eng,cmds[eng],None,8)),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);time.sleep(2)
    port=PORTS[eng];new=lambda:socket.create_connection(("127.0.0.1",port),20)
    try:
        conns=[new() for _ in range(N)]
        for k,s in enumerate(conns):put(s,k,b"abc")
        start=rss(p.pid)[0];out=[]
        for w in range(WAVES):
            err=[]
            def run(k):
                try:
                    if FRESH: conns[k].close();conns[k]=new()
                    put(conns[k],k,BODY);put(conns[k],k,b"abc")
                except Exception as e: err.append(repr(e))
            ts=[threading.Thread(target=run,args=(k,)) for k in range(N)]
            [t.start() for t in ts];[t.join() for t in ts];assert not err,err[:2]
            time.sleep(.05);out.append(rss(p.pid)[0])
        pts=[i for i in (1,2,3,5,10,20,50,100,200,300,400,600,800) if i<=WAVES]
        q=WAVES//4
        time.sleep(1.5);calm=rss(p.pid)[0]
        print(eng,work,N,sys.argv[2],"start",start,"after",{i:out[i-1] for i in pts},"max of quarters",[max(out[i*q:(i+1)*q]) for i in range(4)],"peak",rss(p.pid)[1],"after 1.5 s",calm,flush=True)
    except Exception as e: print(eng,"failed",repr(e)[:200],flush=True)
    finally: p.kill();p.wait()
