"""Validate complete comparison coverage and summarize counts by prefix type."""
import json,sys
from collections import Counter
from pathlib import Path
source=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).with_name('results.log')
sets={}
for line in source.read_text().splitlines():
    if ' {"fresh"' in line:
        name,values=line.split(' ',1)
        if name in sets: raise ValueError('duplicate '+name)
        sets[name]=json.loads(values)
if set(sets)!={'Go','Kestrel','C#','Blood','Rattle'}: raise ValueError('missing target')
for name,rows in sets.items():
    if set(rows)!={'fresh','pipelined','serial'}: raise ValueError('missing schedule')
    for mode,counts in rows.items():
        if len(counts)!=51 or any(sum(c.values())!=3 for c in counts):
            raise ValueError('missing or extra observations')
        if name in ('C#','Blood','Rattle'):
            for i,c in enumerate(counts):
                expected='silent' if not i else '200' if i==50 else '400'
                if c!={expected:3}: raise ValueError((name,mode,i,c))
        print(name,mode,'idle',counts[0],'incomplete',dict(sum(map(Counter,counts[1:-1]),Counter())),
              'complete',counts[-1])
print('Validated 2295 observations including 1377 direct endpoint checks')
