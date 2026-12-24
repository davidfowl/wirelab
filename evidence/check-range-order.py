"""An identical status lookup is compatible with two different validity decisions."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tests.server.range_checks import observe, R, CR
from tests.interop import server

def snapshot(dll):
    return subprocess.check_output(['dotnet',str(dll),'rangegate-cil'])

def check(dll,changed):
    with server(['dotnet',str(dll),'serve'],18094):
        for pair in (b'99-98',b'010-9',b'9'*4000+b'-'+b'9'*3999):
            observe(18094,R+pair+CR,416 if changed else 200)
            observe(18094,R+b'1-1,'+pair+CR,206 if changed else 200,(1,1))
        observe(18094,R+b'98-99'+CR,416)
        observe(18094,R+b'1-1,98-99'+CR,206,(1,1))

with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as td:
    out=Path(td)
    project=ROOT/'direct/csharp'
    dll=Path('bin/Release/net11.0/Direct.dll')
    for src in [ROOT/'global.json',project/'Direct.csproj',*project.glob('*.cs')]:
        shutil.copy(src,out)
    source=out/'Ranges.cs'
    text=source.read_text()
    assert text.count('if (Reversed(left,right))')==1
    source.write_text(text.replace('if (Reversed(left,right))','if (a>b)'))
    subprocess.run(['dotnet','build','-c','Release'],cwd=out,check=True)
    assert snapshot(project/dll)==snapshot(out/dll)
    check(project/dll,False)
    check(out/dll,True)
    print('Identical RangeGate CIL and cells. Comparing clipped positions changed 200 to 416 or 206 on reversed members.')
    print('Valid out-of-bounds members and the following response were unchanged.')
