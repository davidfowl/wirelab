"""Count published CVE records once and emit a triage index, never a proof count.

Accept the CVE Program's double-zipped baseline as a local argument.
Only published metadata is used. Do not fetch PoCs or scan any systems.
"""
import csv, hashlib, json, re, sys, shutil, zipfile
from pathlib import Path
from collections import Counter
from tempfile import TemporaryFile

ROOT = Path(__file__).resolve().parent
URL = 'https://github.com/CVEProject/cvelistV5/releases/download/cve_2026-12-23_0500Z/2026-12-23_all_CVEs_at_midnight.zip.zip'
DIGEST = 'f82a10e2b6bd5c247bacbe2c4c07f625f9627b19a8a682fca28ce6d57013c81a'
RULES = {
    "byte-ranges":r"\b(?:byte[ -]?ranges?|content-range|if-range|accept-ranges|range[ -](?:header|request|filter|field)s?|multipart/byteranges|http[ -]ranges?)\b",
    "CWE-444":r"\bCWE-444\b",
    "smuggling":r"\b(?:http|request|response)[ -]+(?:request[ /-]+(?:response[ -]+)?)?smuggl\w*",
    "framing":r"\b(?:transfer[ -]encoding|content[ -]length|chunked[ -](?:transfer|encoding|body|message)|chunk[ -](?:size|extensions?)|http[ -]trailers?)\b",
    "desync":r"\b(?:http|request|response|connection)[ -]desync\w*",
    "splitting":r"\b(?:http|request|response)[ -]splitting\b",
}
patterns = [(k,re.compile(v,re.I)) for k,v in RULES.items()]

def screen(z):
    rows, total, counts, seen = [], 0, Counter(), set()
    for entry in z.infolist():
        if not re.search(r'(?:^|/)CVE-\d{4}-\d+\.json$',entry.filename):
            continue
        item = json.loads(z.read(entry))
        meta = item['cveMetadata']
        if meta['state'] != 'PUBLISHED': continue
        uid = meta['cveId']
        if uid in seen: raise ValueError(uid)
        seen.add(uid)
        total += 1
        c = item['containers']['cna']
        title = c.get('title','')
        text = ' '.join([title, *(d['value'] for d in c.get('descriptions',[]) if d.get('lang','').lower().startswith('en')),
                        json.dumps(c.get('problemTypes',[]))])
        reasons = [k for k,p in patterns if p.search(text)]
        if not reasons: continue
        counts.update(reasons)
        rows.append((uid,'|'.join(reasons),'https://www.cve.org/CVERecord?id='+uid))
    rows.sort()
    with (ROOT/'candidates.csv').open('w',newline='') as fp:
        w=csv.writer(fp)
        w.writerow(['record','matched_signals','record_url'])
        w.writerows(rows)
    summary = dict(source=URL,sha256=DIGEST,published=total,unique_candidates=len(rows),
                   overlapping_signals=dict(counts),patterns=RULES)
    (ROOT/'inventory.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(total,len(rows),counts)

if __name__ == '__main__':
    path=Path(sys.argv[1])
    with path.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=DIGEST: raise ValueError('unexpected archive hash')
    with zipfile.ZipFile(path) as outer, TemporaryFile(dir=path.parent) as tmp:
        [name]=[n for n in outer.namelist() if n.endswith('.zip')]
        with outer.open(name) as source: shutil.copyfileobj(source,tmp)
        with zipfile.ZipFile(tmp) as z: screen(z)
