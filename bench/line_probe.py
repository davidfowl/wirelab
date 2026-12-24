"""Deterministic paired measurements of only the Blood byte step."""
from pathlib import Path
import resource
import csv,hashlib,random,shutil,statistics,subprocess,sys,tempfile
root=Path(__file__).resolve().parents[1]
def cpu():
    t=resource.getrusage(resource.RUSAGE_CHILDREN)
    return round((t.ru_utime+t.ru_stime)*1e9)

def measure(exe):
    data={
        'head':'GET /health HTTP/1.1\r\nHost: local.test\r\nAccept: */*\r\n\r\n',
        'long':'X-Trace: '+'a'*512+'\r\n',
        'many':'X:a\r\n'*50+'\r\n',
    }
    writer=csv.writer(sys.stdout)
    writer.writerow(['input','trial','first','octets','sum','table_ns','range_ns','ratio','table_process_cpu_ns','range_process_cpu_ns','cpu_ratio'])
    rng=random.Random(9112)
    for label,sequence in data.items():
        expected=0
        after=False
        for b in sequence.encode():
            if after: action=3 if b==10 else 0
            elif b==13: action=2
            else: action=int(b==9 or b>=32 and b!=127)
            expected+=action
            after=action==2
        if after: raise ValueError('nonrepeating state')
        samples=[]
        costs=[]
        order=['table','range']*6
        rng.shuffle(order)
        for trial,first in enumerate(['range']+order):
            times={}
            durations={}
            for kind in [first,'range' if first=='table' else 'table']:
                before=cpu()
                raw=subprocess.check_output([str(exe),kind,sequence],timeout=8)
                durations[kind]=cpu()-before
                ns,checksum=map(int,raw.split())
                if ns<=0 or checksum!=expected*20000: raise RuntimeError(raw)
                times[kind]=ns
            if trial:
                ratio=times['table']/times['range']
                samples.append(ratio)
                costs.append(durations['table']/durations['range'])
                writer.writerow([label,trial,first,len(sequence)*20000,checksum,times['table'],times['range'],round(ratio,3),durations['table'],durations['range'],round(costs[-1],3)])
        print(label,'median paired ratio',round(statistics.median(samples),2),'range',round(min(samples),2),round(max(samples),2),'process CPU median',round(statistics.median(costs),2),'range',round(min(costs),2),round(max(costs),2),file=sys.stderr)
with tempfile.TemporaryDirectory(dir=root.parent/'scratch') as tmp:
    d=Path(tmp)
    for name in ['package.blood','line_table.blood']:
        shutil.copy(root/'direct/blood'/name,d)
    shutil.copy(root/'bench/line_probe.blood',d/'main.blood')
    shutil.copy(root/'bench/reference.blood',d/'reference.blood')
    subprocess.run(['blood','build','-o','probe'],cwd=d,check=True,stdout=sys.stderr)
    print('probe sha256',hashlib.sha256((d/'probe').read_bytes()).hexdigest(),file=sys.stderr)
    measure(d/'probe')
