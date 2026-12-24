"""Independent byte oracle for request PORT METHOD TARGET [NAME VALUE]..."""
import os, socket, subprocess, select
from concurrent.futures import ThreadPoolExecutor

clients = {
    'C#': ['dotnet','direct/csharp/bin/Release/net11.0/Direct.dll'],
    'Blood': ['direct/blood/wire'],
    'Rattle': [os.environ.get('RATTLE_EXE','rattle/bazel-bin/wire')],
}
def check(cmd):
    with socket.socket() as listener, ThreadPoolExecutor(1) as pool:
        listener.bind(('127.0.0.1',0))
        listener.listen()
        listener.settimeout(8)
        port=str(listener.getsockname()[1])
        def run(args,body):
            return subprocess.run(cmd+['request',*args],input=body,capture_output=True,timeout=20)
        def valid(method,target,extra=(),body=b'',length=False,reply=None,expected=None):
            lines=[f'{method} {target} HTTP/1.1',f'Host: 127.0.0.1:{port}','Connection: close']
            lines.extend(f'{name}: {value}' for name,value in extra)
            if length: lines.append(f'Content-Length: {len(body)}')
            head=('\r\n'.join(lines)+'\r\n\r\n').encode()
            assert len(head)<=65536
            args=[port,method,target,*[s for pair in extra for s in pair]]
            future=pool.submit(run,args,body)
            try:
                conn,_=listener.accept()
            except TimeoutError:
                raise AssertionError((method,target[:20],future.result().stderr[:256]))
            with conn:
                conn.settimeout(8)
                conn.sendall(b'HTTP/1.1 103 Early Hints\r\n\r\n')
                for block in (head,body):
                    pos=0
                    while pos<len(block):
                        data=conn.recv(min(65536,len(block)-pos))
                        assert data and data==block[pos:pos+len(data)],(pos,data[:100])
                        pos+=len(data)
                if reply is None:
                    reply=b'HTTP/1.1 200 OK\r\nContent-Length: 7\r\n\r\n'
                    expected=b'200 0\n' if method=='HEAD' else b'200 7\nok\x00\xffend'
                    if method!='HEAD': reply+=b'ok\x00\xffend'
                conn.sendall(reply)
                conn.shutdown(socket.SHUT_WR)
                assert conn.recv(1)==b''
            r=future.result()
            if expected is None:
                assert r.returncode>0 and not r.stdout
            else:
                assert (r.returncode,r.stdout)==(0,expected),(method,r.stderr[:256],r.stdout[:100])
            return len(head)
        def reject(args,body=b'',p=port):
            r=run([p,*args],body)
            assert r.returncode in (1,2) and not r.stdout,(args[:1],r.returncode,r.stderr[:100])
            assert not select.select([listener],[],[],0)[0],args[:1]
        base=valid('GET','/')
        valid('HEAD','/encoded/%2F?a=b&c=%20')
        valid('OPTIONS','*')
        valid('POST','/empty',length=True)
        valid("M-SEARCH","/hello", [('X-Item','first'),('x-item','second\tvalue'),('X-Empty','')])
        valid('PATCH','/bytes',[('Content-Type','application/octet-stream')],bytes(range(256))*65,True,
              b'HTTP/1.1 201 Created\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nok\r\n0\r\n\r\n',b'201 2\nok')
        valid('GET','/',reply=b'HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nab')
        valid('GET','/',reply=b'HTTP/1.1 101 Switching Protocols\r\n\r\n')
        valid('PUT','/limit',body=b'z'*(1<<24),length=True)
        valid('GET','/'+'a'*8178)
        valid('GET','/',[('X','v')]*98)
        valid('POST','/',[('X','v')]*97,length=True)
        fill=[('X','v'*8189)]*7
        remainder=65536-base-7*8194-5
        assert valid('GET','/',fill+[('Y','a'*remainder)])==65536
        invalid=[['GET','*'],['POST','/bad%'],['GET','/a%2z'],['GET','/#frag'],['GET','/a b'],
                 ['GET','/a\nb'],['GET','/é'],['GET','http://example.org/'],['GET',''],
                 ['CONNECT','/'],['TRACE','/'],['','/'],['G ET','/'],['GET','/','odd'],
                 ['GET','/','Bad Name','v'],['GET','/','','v'],['GET','/','A','a\r\nb'],
                 ['GET','/','X','\x7f'],['GET','/','X','é'],['GET','/'+'a'*8179],
                 ['GET','/','X','v'*8190], ['GET','/',*['X','v']*99], ['POST','/',*['X','v']*98],
                 ['GET','/',*[s for pair in fill for s in pair],'Y','a'*(remainder+1)]]
        for name in 'hOSt conNection CONTENT-length Transfer-Encoding TE trailer Upgrade Expect Keep-Alive Proxy-Connection'.split():
            invalid.append(['GET','/',name,'v'])
        for args in invalid: reject(args)
        for method in ('GET','HEAD','OPTIONS','DELETE'): reject([method,'/'],b'x')
        reject(['POST','/'],b'x'*((1<<24)+1))
        for p in ('0'+port,'+'+port,port+' '): reject(['GET','/'],p=p)
        return len(invalid)+8

if __name__=='__main__':
    for name,cmd in clients.items():
        print(name,check(cmd),'pre-connect refusals, 11 exact successful exchanges, 2 response rejections',flush=True)

def matrix():
    from tests.interop import server
    data=bytes(range(256))*33
    for peer,port in [('C#',18094),('Blood',18095),('Rattle',18092)]:
        cmd=clients[peer]+([] if peer=='Rattle' else ['serve'])
        with server(cmd,port):
            for name,client in clients.items():
                for args,body,status,result in [
                    (['GET','/authority'],b'',200,f'127.0.0.1:{port}'.encode()),
                    (['GET','/health','Range','bytes=1-2'],b'',206,b'k\n'),
                    (['HEAD','/health'],b'',200,b''),
                    (['POST','/echo','Content-Type','application/octet-stream'],data,200,data),
                    (['POST','/echo',*['X','v']*97],b'',200,b''),
                    (['GET','/status/204'],b'',204,b'')]:
                    r=subprocess.run(client+['request',str(port),*args],input=body,capture_output=True,timeout=15)
                    expected=f'{status} {len(result)}\n'.encode()+result
                    if r.returncode or r.stdout!=expected:
                        raise RuntimeError((name,peer,args[:3],r.returncode,r.stdout[:80],r.stderr[:120]))
                print(name,'to',peer,'6 exchanges passed',flush=True)

if __name__=='__main__':
    matrix()
