"""Check that the C# socket watch forgets no request, and four altered versions (#295)."""
from pathlib import Path
import hashlib,os,shutil,subprocess,tempfile
root=Path(__file__).resolve().parent
jar=Path(os.getenv('TLC_JAR',root.parents[1]/'scratch/tla2tools.jar'))
if hashlib.sha256(jar.read_bytes()).hexdigest()!='936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88':
    raise RuntimeError('unexpected TLC jar')
LOST,STUCK='Invariant Remembered is violated','Temporal properties were violated'
for fault,expect in (('none','No error has been found'),('forgetReport',LOST),('armBlind',LOST),('keepBatch',STUCK),('noTakeOver',STUCK)):
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(root/'SocketWatch.tla',tmp)
        Path(tmp,'SocketWatch.cfg').write_text((root/'SocketWatch.cfg').read_text().replace('"none"',f'"{fault}"'))
        p=subprocess.run(['java',f'-Djava.io.tmpdir={tmp}','-Xmx1g','-XX:+UseParallelGC','-cp',str(jar),'tlc2.TLC','-workers','1','SocketWatch'],
                         cwd=tmp,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=900)
    if expect not in p.stdout or (p.returncode==0)!=(fault=='none'): raise ValueError(fault+'\n'+p.stdout[-2500:])
    print(f'{fault}: {expect}. {[line for line in p.stdout.splitlines() if "distinct states found" in line][-1]}',flush=True)
