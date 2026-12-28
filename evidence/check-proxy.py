"""Check the rules for forwarding in lean/Proxy.lean, and that altered rules fail."""
from pathlib import Path
import subprocess,tempfile
root=Path(__file__).resolve().parents[1]
source=(root/'lean/Proxy.lean').read_text()
CHANGES=[
    ('forward a field that the client named','|| named.contains f.name)\n\ndef',')\n\ndef','stays'),
    ("keep the client's copy of a field the proxy writes",'|| own.contains f.name ||','||','ours'),
    ('write first, then remove what the client named',
     'received.filter (keep hop own named) ++ added','(received ++ added).filter (keep hop own named)','written'),
    ('turn the order of the fields around',
     'received.filter (keep hop own named) ++ added','(received.filter (keep hop own named)).reverse ++ added','order'),
    ('leave Max-Forwards as received','some (min (received - 1) cap)','some (min received cap)','ends'),
    ('send chunks to an HTTP/1.0 client','if old then .close else .chunked','.chunked','noChunksToOld'),
    ('end a request by closing','if old then .close else .chunked','.close','requestEnds'),
    ('share a connection with bytes left over','&& e.extra == 0 ','','clean'),
]
with tempfile.TemporaryDirectory(prefix='proxy.') as tmp:
    def lean(text):
        path=Path(tmp)/'Proxy.lean'; path.write_text(text)
        return subprocess.run(['lean',str(path)],capture_output=True,text=True)
    good=lean(source)
    if good.returncode or 'sorryAx' in good.stdout: raise SystemExit(good.stdout+good.stderr)
    print(good.stdout,end='')
    for name,old,new,theorem in CHANGES:
        if source.count(old)!=1: raise SystemExit('The rule moved: '+name)
        bad=lean(source.replace(old,new))
        # `erased` and later lemmas may fail too. The named one has to.
        if bad.returncode!=1 or not any(f"'Proxy.{theorem}'" in l and 'sorryAx' in l for l in bad.stdout.splitlines()):
            raise SystemExit(f'Lean accepted "{name}"\n{bad.stdout}{bad.stderr}')
        print('Lean rejected: '+name)
