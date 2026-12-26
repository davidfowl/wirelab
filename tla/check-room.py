"""Check how a connection moves between the room and a worker, and four altered versions (#270)."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib,os,shutil,subprocess,tempfile
root=Path(__file__).resolve().parent
jar=Path(os.getenv('TLC_JAR',root.parents[1]/'scratch/tla2tools.jar'))
if hashlib.sha256(jar.read_bytes()).hexdigest()!='936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88':
    raise RuntimeError('unexpected TLC jar')
PASSED,RULES,STUCK='No error has been found','Invariant Rules is violated','Temporal properties were violated'
# Alike connections may be merged for safety, but not for progress.
RUNS=[('Room','none',PASSED),('RoomProgress','none',PASSED),('Room','noTurn',RULES),('Room','closeUnread',RULES),
      ('RoomProgress','armFirst',STUCK),('RoomProgress','forgetListener',STUCK)]
def check(run):
    config,fault,expect=run
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(root/'Room.tla',tmp)
        Path(tmp,'Room.cfg').write_text((root/f'{config}.cfg').read_text().replace('"none"',f'"{fault}"'))
        p=subprocess.run(['java',f'-Djava.io.tmpdir={tmp}','-Xmx1g','-XX:+UseParallelGC','-cp',str(jar),'tlc2.TLC','-workers','1','Room'],
                         cwd=tmp,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=900)
    if expect not in p.stdout or (p.returncode==0)!=(fault=='none'): raise ValueError(fault+'\n'+p.stdout[-2000:])
    states=[line for line in p.stdout.splitlines() if 'distinct states found' in line][-1]
    return f'{config} {fault}: {expect}. {states}'
with ThreadPoolExecutor(2) as pool:
    for line in pool.map(check,RUNS): print(line,flush=True)
