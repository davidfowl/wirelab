"""Second independent text screen of published CNA metadata for HTTP handoffs."""
import csv,hashlib,json,re,shutil,sys,zipfile
from pathlib import Path
from tempfile import TemporaryFile
from inventory import ROOT, DIGEST

RULES = {
    'switch': r'\b(?:101[ -]+switching|switching protocols|101 (?:status|response)|(?:response|status)(?: code)? (?:of )?101)\b',
    'upgrade-field': r'\bupgrade[\x22\x27`]? (?:http )?(?:header|field|token)s?\b|\bconnection:\s*upgrade\b|\bupgrade:\s*(?:websocket|h2c)\b',
    'http-upgrade': r'\b(?:https?(?:/1[.]1)?|web[ -]?socket|h2c)[ -]+upgrade(?:s|d| request)?\b',
    'connect-method': r'\b(?:HTTP(?:/1[.]1)?[ -]+CONNECT\b|CONNECT[ -]+(?:method|request|tunnel|verb)s?\b)',
}

def collect(archive,rules=RULES,dest='switch-screen.json'):
    with (ROOT/'candidates.csv').open() as f:
        baseline={r['record'] for r in csv.DictReader(f)}
    hits={}
    patterns={k:re.compile(v,0 if k=='connect-method' else re.I) for k,v in rules.items()}
    seen=set()
    for e in archive.infolist():
        if not re.search(r'(?:^|/)CVE-\d{4}-\d+\.json$',e.filename): continue
        raw=archive.read(e)
        item=json.loads(raw)
        meta=item['cveMetadata']
        if meta['state']!='PUBLISHED': continue
        uid=meta['cveId']
        if uid in seen: raise ValueError(uid)
        seen.add(uid)
        cna=item['containers']['cna']
        texts=[cna.get('title','')]+[d['value'] for d in cna.get('descriptions',[]) if d.get('lang','').lower().startswith('en')]
        tags=[k for k,p in patterns.items() if any(p.search(s) for s in texts)]
        if not tags: continue
        hits[uid]=dict(signals=tags,baseline=uid in baseline,record_sha256=hashlib.sha256(raw).hexdigest())
    if len(seen)!=json.loads((ROOT/'inventory.json').read_text())['published']: raise ValueError('count changed')
    result=dict(archive_sha256=DIGEST,published=len(seen),rules=rules,records=hits)
    (ROOT/dest).write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
    print(len(seen),'published,',len(hits),'matched,',sum(v['baseline'] for v in hits.values()),'also in the original screen')

if __name__=='__main__':
    path=Path(sys.argv[1])
    with path.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=DIGEST: raise ValueError('unexpected archive hash')
    with zipfile.ZipFile(path) as archive, TemporaryFile(dir=path.parent) as tmp:
        [name]=[n for n in archive.namelist() if n.endswith('.zip')]
        with archive.open(name) as source: shutil.copyfileobj(source,tmp)
        with zipfile.ZipFile(tmp) as z: collect(z)
