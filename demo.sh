#!/usr/bin/env bash
# Run from a bootstrapped workspace. Never substitute compatibility binaries.
set -euo pipefail
cd "$(dirname "$0")"
source env.sh
export RATTLE_EXE=rattle/bazel-bin/wire
if [[ ${1:-} == --build ]]; then
    shift
    dotnet build direct/csharp -c Release -t:Rebuild
    python -u evidence/check-blood-repeat.py --install
    (cd rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :wire)
fi
if [[ ! -f direct/csharp/bin/Release/net11.0/Direct.dll || ! -x direct/blood/wire || ! -x $RATTLE_EXE ]]; then
    echo 'Build the native clients and servers with ./demo.sh --build' >&2
    exit 1
fi
cmp "$RATTLE_EXE.verdict" "$RATTLE_EXE"
case "$*" in
    "serve csharp") exec dotnet direct/csharp/bin/Release/net11.0/Direct.dll serve ;;
    "serve blood")  exec direct/blood/wire serve ;;
    "serve rattle") exec "$RATTLE_EXE" ;;
    "") ;;
    *) echo 'Usage  ./demo.sh [--build] [serve csharp|blood|rattle]' >&2; exit 2 ;;
esac
python -u - <<'PY'
from tests.interop import server
from tests.client.request_checks import clients
from subprocess import run

def exchange(cmd,body,expected):
    proc=run(cmd,input=body,capture_output=True,timeout=12)
    if proc.returncode or proc.stdout!=expected:
        raise RuntimeError((cmd,proc.returncode,proc.stdout[:100],proc.stderr[:180]))

for name,port in [('C#',18094),('Blood',18095),('Rattle',18092)]:
    cmd=clients[name]+([] if name=='Rattle' else ['serve'])
    with server(cmd,port):
        base=f'http://127.0.0.1:{port}'
        print(f'\n{name} server   {base}')
        for path,data,body in [('/health',[],b'ok\n'),('/echo',['--data-binary','hello world'],b'hello world')]:
            curl=['curl','--disable','--noproxy','*','--http1.1','--silent','--show-error','--include']
            r=run(curl+data+[base+path],capture_output=True,timeout=8,check=True)
            head,sep,content=r.stdout.partition(b'\r\n\r\n')
            if not sep or head.splitlines()[0]!=b'HTTP/1.1 200 OK' or content!=body:
                raise RuntimeError((name,path,r.stdout[:200]))
            print(f'  {"POST" if data else "GET"} {path}  {head.splitlines()[0].decode()}  {content!r}')
        for client,args in clients.items():
            exchange(args+['request',str(port),'HEAD','/health'],b'',b'200 0\n')
            data=b'hello world\x00\xff\r\n'
            exchange(args+['upload',str(port)],data,data)
            print(f'  {client} client   HEAD returned no body   chunked POST echoed all {len(data)} bytes')
print('\nAll 24 exchanges passed. Demo listeners stopped.')
PY
