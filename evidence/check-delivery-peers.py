"""Test sensitivity of the two other clients to the same size mutation."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tests.client.range_client_checks import fixture, origin, partial_reply


def change(file,before,after):
    code=file.read_text()
    assert code.count(before)==1
    file.write_text(code.replace(before,after))


def exercise(client,mutated):
    wire=partial_reply(1,3)
    with origin() as sock:
        fixture(sock,[str(client)],wire,b'206 2 1-1\nxy' if mutated else None)
        fixture(sock,[str(client)],partial_reply(2,3),None if mutated else b'206 2 1-2\nxy')


def main(mode):
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp:
        work=Path(tmp)
        blood=work/'blood'
        blood.mkdir()
        for src in (ROOT/'src/blood').glob('[!.]*.blood'):
            shutil.copy(src,blood)
        change(blood/'range_client.blood','r.last-r.first+1 == size','r.last-r.first+2 == size')
        subprocess.run(['blood','build','-o','changed'],cwd=blood,check=True)
        exercise(ROOT/'src/blood/wire',False)
        exercise(blood/'changed',True)
        print('Blood size mutation released two bytes for 1-1 and rejected a valid 1-2')
        if mode=='compat':
            shutil.copytree(ROOT/'src/rattle/src',work/'src')
            change(work/'src/ranges.rs','size==last-first+1','size==last-first+2')
            subprocess.run(['rustc','--edition=2024','-A','dead_code','src/main.rs','-o','changed'],cwd=work,check=True)
            exercise(ROOT/'src/rattle/compat',False)
            exercise(work/'changed',True)
            print('Rust compatibility size mutation released two bytes for 1-1 and rejected a valid 1-2')

if __name__=='__main__':
    main(sys.argv[1] if len(sys.argv)>1 else 'native')
