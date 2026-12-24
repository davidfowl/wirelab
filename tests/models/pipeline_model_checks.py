"""Project the bounded TLA+ response histories onto actual client inputs."""
import socket
from tla.histories import pipeline
from tests.client.client_pipeline import HINT, EMPTY, process, peer, result
from tests.client.dispatch_checks import FIVE
from tests.client.responses import ADDR, DIRECT_CLIENTS, request

def main():
    with socket.create_server(ADDR) as listener:
        listener.settimeout(8)
        for cmd in DIRECT_CLIENTS:
            for history in sorted(pipeline()):
                with process(cmd,['HEAD','GET']) as p, peer(listener) as (s,r):
                    request(r,'HEAD',1)
                    request(r,'GET',2)
                    s.sendall(b''.join({103:HINT,200:FIVE,204:EMPTY}[x] for x in history))
                    s.shutdown(socket.SHUT_WR)
                    result(p,b'200 0\n204 0\n')
            print(cmd,'six HEAD/GET histories with zero to two 103s passed')

if __name__ == '__main__':
    main()
