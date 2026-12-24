"""Locate both normalized-name branches and export the actual argument bytes."""
import json
from pathlib import Path
import subprocess

INSPECT=Path(__file__).resolve().parent/'inspect/bin/Release/net11.0/Inspect.dll'

def extract(dll,path):
    info=json.loads(subprocess.check_output(['dotnet',str(INSPECT),str(dll)]))
    raw=bytes.fromhex(info['bytes'])
    rows=info['rows']
    by_pc={r['start']:i for i,r in enumerate(rows)}
    pred={pc:set() for pc in by_pc}
    for r in rows:
        for dst in r['targets']: pred[dst].add(r['start'])
        if r['flow'] in ['Next','Call','Cond_Branch','Meta']:
            pred[r['end']].add(r['start'])
    def unique(symbol):
        [i]=[i for i,r in enumerate(rows) if r['symbol']==symbol]
        return i
    def code(r):
        return raw[r['start']:r['end']]
    def straight(block,previous):
        for r in block:
            if r['start'] in info['roots'] or pred[r['start']]!={previous}:
                raise ValueError('alternate entry to argument preparation')
            previous=r['start']
    t='System.ValueTuple`2[System.String,System.String]'
    index=unique('Wire::'+t+' Field(System.String)')
    unpack=rows[index+1:index+6]
    if [r['name'] for r in unpack]!=['dup','ldfld','stloc.s','ldfld','stloc.s']:
        raise ValueError('unexpected field tuple')
    straight(unpack,rows[index]['start'])
    for i in (1,2):
        if unpack[2*i-1]['symbol']!=f'{t}::System.String Item{i}':
            raise ValueError('wrong tuple element')
    name,value=code(unpack[2])[1],code(unpack[4])[1]
    if name==value: raise ValueError('aliased locals')
    push='Wire+Tags::Void Push(System.String, Boolean)'
    calls=[r for r in rows if r['symbol']==push]
    if len(calls)!=2: raise ValueError('unexpected number of tag calls')
    result={'valueSlot':value,'push':list(code(calls[0])[1:])}
    for literal,member in [('if-match','required'),('if-none-match','excluded')]:
        i=unique(literal)
        load,string,eq,branch=rows[i-1:i+3]
        if (code(load)!=bytes([17,name]) or string['name']!='ldstr'
            or eq['symbol']!='System.String::Boolean op_Equality(System.String, System.String)'
            or eq['name']!='call' or branch['name'] not in ('brtrue','brtrue.s')):
            raise ValueError('unexpected header comparison')
        straight([string,eq,branch],load['start'])
        [target]=branch['targets']
        j=by_pc[target]
        arm=rows[j:j+5]
        straight(arm,branch['start'])
        if (arm[1]['name']!='ldflda' or '::Tags <'+member+'>5__' not in arm[1]['symbol']
            or arm[-1]['symbol']!=push):
            raise ValueError('wrong condition destination')
        result[member+'Field']=list(code(arm[1])[1:])
        result[member+'Code']=list(raw[target:arm[-1]['end']])
    if result['requiredField']==result['excludedField']:
        raise ValueError('aliased condition storage')
    path.write_text('namespace TagCallerBytes\n'+''.join(
        f'def {k} : {"Nat" if isinstance(v,int) else "List Nat"} := {v}\n'
        for k,v in result.items())+'end TagCallerBytes\n')
