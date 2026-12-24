"""Exercise restricted LLVM linkage rules using a fresh --emit ir directory."""
import contextlib,io,re,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from verification.blood_ir import extract

def run(folder):
    # Build a minimal reader fixture from the emitted function bodies. Place
    # the internal symbol in its own module for a controlled locality test.
    functions={}
    for path in Path(folder).glob('*.ll'):
        for m in re.finditer(r'^define (hidden|internal) [^\n]*@blood\$wire_wire\.(select|coding_step|line_step)\$([a-f0-9]{32})\([^\n]*\n.*?^}\n',path.read_text(),re.M|re.S):
            if m[2] in functions: raise ValueError('duplicate primary body')
            functions[m[2]]=m[0]
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        for name,fn in functions.items():
            (d/(name+'.ll')).write_text(fn)
        p=d/'coding_step.ll'
        ir=p.read_text().replace('define hidden ','define internal ',1)
        p.write_text(ir)
        def read():
            with contextlib.redirect_stdout(io.StringIO()):
                extract(d,d/'out.lean')
        read()
        sym=re.search(r'@blood\$wire_wire\.coding_step\$[a-f0-9]{32}',ir)[0]
        for name,extra in [('second body',ir),('external reference',f'declare fastcc i64 {sym}(i64, i64)\n')]:
            (d/'other.ll').write_text(extra)
            try: read()
            except ValueError as e:
                if str(e)!='Nonlocal or duplicate internal definition for coding_step': raise
                print('Rejected',name,'for an internal LLVM symbol')
            else: raise ValueError(name)
if __name__=='__main__': run(sys.argv[1])
