"""What does the next large upload cost after the memory has gone back?

python3 tools/netns.py python3 bench/soak/rattle/worker_recovery/ceiling/gap.py OLD_STORE NEW_STORE"""
import socket,subprocess,sys,threading,time,os,statistics as st
BODY=b"x"*4194304;HZ=os.sysconf("SC_CLK_TCK")
def put(s,body):
    s.sendall(b"PUT /k HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n"%len(body)+body);b=b""
    while b"\r\n\r\n" not in b:b+=s.recv(4096)
def cpu(p):
    f=open(f"/proc/{p}/stat").read().rsplit(")",1)[1].split();return (int(f[11])+int(f[12]))/HZ*1000
for r in range(3):
  for b in sys.argv[1:3][::1-2*(r%2)]:
    p=subprocess.Popen([b,"18127","8","64"],stdout=subprocess.DEVNULL);time.sleep(1)
    s=socket.create_connection(("127.0.0.1",18127));g=socket.create_connection(("127.0.0.1",18127));g.setsockopt(6,1,1)
    put(g,b"abc");put(s,b"abc");stop=[];lat=[]
    def gets():
        while not stop:
            a=time.perf_counter();g.sendall(b"GET /none HTTP/1.1\r\nHost: x\r\n\r\n");g.recv(4096);lat.append((time.perf_counter()-a)*1e6);time.sleep(.02)
    t=threading.Thread(target=gets);t.start();c=cpu(p.pid);u=[]
    for _ in range(20):
        time.sleep(.7);a=time.perf_counter();put(s,BODY);u.append((time.perf_counter()-a)*1e3)
    c=cpu(p.pid)-c;stop.append(1);t.join();lat.sort()
    print(b,"upload ms median %.2f"%st.median(u),"cpu ms %.0f"%c,"GET us p50 %.0f p99 %.0f max %.0f"%(lat[len(lat)//2],lat[len(lat)*99//100],lat[-1]),flush=True);p.kill();p.wait()
