"""Scripted origin for request identity and bounded pipeline recovery."""
import select
import socket
import sys
from tests.client.responses import ADDR, DIRECT_CLIENTS, FIXED, BINARY, OK, request
from tests.client.client_pipeline import process, peer, result, EMPTY, HINT, CLOSE, HUGE

def finish(listener,p,out,code):
    result(p,out,code)
    # The process has exited, so a third attempted connection is observable.
    assert not select.select([listener],[],[],0)[0], 'unexpected additional connection'

def serial(r,s,method,n):
    request(r,method,n)
    assert not select.select([s],[],[],.04)[0], 'pipelined during recovery'

def recover(listener,cmd,completed):
    methods=['GET','HEAD','GET','HEAD']
    with process(cmd,methods) as p:
        with peer(listener) as (s,r):
            for i,m in enumerate(methods,1): request(r,m,i)
            if completed: s.sendall(EMPTY*completed)
            s.shutdown(socket.SHUT_WR)
        wanted=b'204 0\n'*completed
        with peer(listener) as (s,r):
            for i in range(completed,len(methods)):
                serial(r,s,methods[i],i+1)
                if methods[i]=='HEAD':
                    s.sendall(HINT+OK+HUGE)
                    wanted+=b'200 0\n'
                else:
                    s.sendall(FIXED)
                    wanted+=b'200 5\n'+BINARY
            finish(listener,p,wanted,0)

def shrink(listener,cmd,explicit,changed=False):
    # After ID 2 succeeds and closes, 3 remains a replay from the original window.
    with process(cmd,['GET']*4) as p:
        with peer(listener) as (s,r):
            for i in range(1,5): request(r,'GET',i)
            s.sendall(CLOSE if explicit else EMPTY)
            s.shutdown(socket.SHUT_WR)
        with peer(listener) as (s,r):
            serial(r,s,'GET',2)
            s.sendall(CLOSE)
        with peer(listener) as (s,r):
            serial(r,s,'GET',3)
            s.shutdown(socket.SHUT_WR)
        if changed:
            with peer(listener) as (s,r):
                request(r,'GET',3)
                s.sendall(EMPTY)
                request(r,'GET',4)
                s.sendall(EMPTY)
            finish(listener,p,b'204 0\n200 1\nz204 0\n204 0\n',0)
            print("Changed C# build sent request 3 three times after a shorter second window")
            return
        finish(listener,p,(b'200 1\nz' if explicit else b'204 0\n')+b'200 1\nz',1)

def beyond(listener,cmd):
    with process(cmd,['GET']*18) as p:
        with peer(listener) as (s,r):
            for i in range(1,17): request(r,'GET',i)
            s.sendall(EMPTY*15)
            s.shutdown(socket.SHUT_WR)
        with peer(listener) as (s,r):
            serial(r,s,'GET',16)
            s.sendall(EMPTY)
            serial(r,s,'GET',17)
            s.shutdown(socket.SHUT_WR)
        with peer(listener) as (s,r):
            serial(r,s,'GET',17)
            s.sendall(EMPTY)
            serial(r,s,'GET',18)
            s.sendall(EMPTY)
            finish(listener,p,b'204 0\n'*18,0)

def exhausted(listener,cmd):
    with process(cmd,['HEAD','GET']) as p:
        for attempt in range(2):
            with peer(listener) as (s,r):
                request(r,'HEAD',1)
                if not attempt: request(r,'GET',2)
                s.shutdown(socket.SHUT_WR)
        finish(listener,p,b'',1)

def partial(listener,cmd):
    wire=HINT+FIXED
    for n in range(1,len(wire)):
        with process(cmd,['HEAD','GET']) as p:
            with peer(listener) as (s,r):
                request(r,'HEAD',1)
                request(r,'GET',2)
                s.sendall(EMPTY+wire[:n])
                s.shutdown(socket.SHUT_WR)
            finish(listener,p,b'204 0\n',1)
    return len(wire)-1

if __name__=='__main__':
    with socket.create_server(ADDR) as listener:
        listener.settimeout(6)
        if sys.argv[1:2]==['--changed']:
            shrink(listener,['dotnet',sys.argv[2]],False,changed=True)
            sys.exit()
        for cmd in DIRECT_CLIENTS:
            for n in range(4): recover(listener,cmd,n)
            exhausted(listener,cmd)
            for explicit in (False,True): shrink(listener,cmd,explicit)
            beyond(listener,cmd)
            print(cmd,'serial recovery for all four unanswered suffixes, preserved retry limit through closes and window boundary')
            print(cmd,'kept completed prefix and refused recovery at',partial(listener,cmd),'nonempty incomplete response prefixes')
