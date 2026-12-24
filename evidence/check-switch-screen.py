"""Audit the supplemental screen independently of the optional raw CVE archive."""
import csv,json,re
from collections import Counter
from inventory import ROOT,DIGEST
from switch_screen import RULES

def require(ok,message):
    if not ok: raise ValueError(message)

def check(report,base,ledger,total):
    require(report['archive_sha256']==DIGEST==ledger['archive_sha256'],'archive mismatch')
    require(report['published']==total and report['rules']==RULES,'screen version changed')
    rows=report['records']
    require(bool(rows),'no candidates')
    groups=Counter()
    for uid,data in rows.items():
        require(re.fullmatch(r'CVE-[0-9]{4}-[0-9]+',uid),uid)
        require(data['baseline'] is (uid in base),'baseline membership '+uid)
        require(re.fullmatch(r'[a-f0-9]{64}',data['record_sha256']),uid)
        require(data['signals'] and data['signals']==[k for k in RULES if k in data['signals']],uid)
        if uid in ledger['records']:
            require(data['record_sha256']==ledger['records'][uid]['record']['record_sha256'],uid)
        groups.update(data['signals'])
    return groups

if __name__=='__main__':
    report=json.loads((ROOT/'switch-screen.json').read_text())
    ledger=json.loads((ROOT/'case-index.json').read_text())
    total=json.loads((ROOT/'inventory.json').read_text())['published']
    with (ROOT/'candidates.csv').open() as f:
        base={r['record'] for r in csv.DictReader(f)}
    groups=check(report,base,ledger,total)
    rows=set(report['records'])
    print(total,'published,',len(rows),'matched,',len(rows & base),'overlap,',len(rows-base),'additional')
    print(len(rows | base),'unique candidates across both screens,',len(rows & ledger['records'].keys()),'supplemental matches already in case index')
    for name in RULES: print(name,groups[name])
    sample=next(iter(rows))
    report['records'][sample]['baseline']=sample not in base
    try: check(report,base,ledger,total)
    except ValueError as err:
        if str(err)!='baseline membership '+sample: raise
    else: raise ValueError('changed membership passed')
    print('Rejected a changed overlap flag')
