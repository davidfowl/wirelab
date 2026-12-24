"""Reproduce bibliographic evidence for already selected defensive proof obligations."""
import hashlib, json, re, shutil, sys, zipfile
from pathlib import Path
from tempfile import TemporaryFile
from inventory import ROOT, DIGEST

def collect(z):
    selected = set(re.findall(r'^\| \[(CVE-\d+-\d+)\]', (ROOT/'CASES.md').read_text(),re.M))
    sources = {}
    ranges = {}
    for e in z.infolist():
        uid = e.filename.rsplit('/',1)[-1].removesuffix('.json')
        if uid not in selected: continue
        item=json.loads(z.read(e))
        meta=item['cveMetadata']
        if meta['cveId']!=uid or meta['state']!='PUBLISHED' or uid in sources:
            raise ValueError(uid)
        cna=item['containers']['cna']
        # Preserve the CNA's original ranges, including custom comparators.
        # These are bibliographic data, never an installed-version verdict.
        keys = ('product','vendor','packageName','versions','defaultStatus','modules','platforms')
        ranges[uid]=[{k:v for k,v in obj.items() if k in keys}
                     for obj in cna.get('affected',[])]
        # Only link vendor publications. Do not fetch external artifacts.
        refs=[]
        for ref in cna.get('references',[]):
            url=ref['url']
            if re.match(r'^https://(lists\.apache\.org/thread/|pkg\.go\.dev/vuln/|cna\.erlef\.org/cves/|nodejs\.org/|nginx\.org/|msrc\.microsoft\.com/|go\.dev/|(?:tomcat|httpd)\.apache\.org/|github\.com/(?:envoyproxy/envoy|python-hyper/h11|benoitc/gunicorn|nodejs/node)/security/advisories/)',url):
                refs.append(url)
        sources[uid]=dict(published=meta['datePublished'],updated=meta.get('dateUpdated'),
                          authority=meta.get('assignerShortName'),vendor_publications=sorted(set(refs)),
                          record_sha256=hashlib.sha256(z.read(e)).hexdigest())
    if sources.keys()!=selected or not selected: raise ValueError(selected-sources.keys())
    (ROOT/'record-versions.json').write_text(json.dumps(ranges,indent=2,sort_keys=True)+'\n')
    result=dict(archive_sha256=DIGEST,records=sources)
    (ROOT/'record-sources.json').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n')
    for k,v in sorted(sources.items()): print(k,v['authority'],v['vendor_publications'][:1])

if __name__=='__main__':
    path=Path(sys.argv[1])
    with path.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=DIGEST: raise ValueError('unexpected archive hash')
    with zipfile.ZipFile(path) as archive, TemporaryFile(dir=path.parent) as tmp:
        [name]=[n for n in archive.namelist() if n.endswith('.zip')]
        with archive.open(name) as source: shutil.copyfileobj(source,tmp)
        with zipfile.ZipFile(tmp) as z: collect(z)
