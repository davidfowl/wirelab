"""Locate both normalized-name branches and export the actual argument bytes."""
import json
from pathlib import Path
import subprocess

INSPECT=Path(__file__).resolve().parent/'inspect/bin/Release/net11.0/Inspect.dll'

def extract(dll,path):
    def inspect(*args):
        data=json.loads(subprocess.check_output(['dotnet',str(INSPECT),*args,str(dll)]))
        rows=data['rows']
        index={r['start']:i for i,r in enumerate(rows)}
        pred={pc:set() for pc in index}
        for r in rows:
            for dst in r['targets']: pred[dst].add(r['start'])
            if r['flow'] in ['Next','Call','Cond_Branch','Meta']:
                pred[r['end']].add(r['start'])
        return data, bytes.fromhex(data['bytes']), rows, index, pred

    info,raw,rows,by_pc,pred=inspect()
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
    index=unique('Wire::'+t+' Field(Http11.HeaderProjection, Boolean ByRef, System.ReadOnlySpan`1[System.Byte])')
    unpack=rows[index+1:index+6]
    if [r['name'] for r in unpack]!=['dup','ldfld','stloc.s','ldfld','stloc.s']:
        raise ValueError('unexpected field tuple')
    straight(unpack,rows[index]['start'])
    for i in (1,2):
        if unpack[2*i-1]['symbol']!=f'{t}::System.String Item{i}':
            raise ValueError('wrong tuple element')
    name,value=code(unpack[2])[1],code(unpack[4])[1]
    if name==value: raise ValueError('aliased locals')
    # Follow the exact normalized pair across the new application boundary.
    call=unique('ServerApplication::Void ObserveHeader(System.String, System.String)')
    receiver,field,key,arg,invoke=rows[call-4:call+1]
    straight([field,key,arg,invoke],receiver['start'])
    if (receiver['name']!='ldarg.0' or field['name']!='ldfld' or
        '::ServerApplication <app>5__' not in field['symbol'] or
        code(key)!=bytes([17,name]) or code(arg)!=bytes([17,value]) or invoke['name']!='callvirt'):
        raise ValueError('Unexpected header forwarding')
    forward=list(code(key)+code(arg))
    info,raw,rows,by_pc,pred=inspect('fixture-header')
    push='FixtureApplication+Tags::Void Push(System.String, Boolean)'
    calls=[r for r in rows if r['symbol']==push]
    if len(calls)!=2: raise ValueError('unexpected number of tag calls')
    result={'nameSlot':name,'valueSlot':value,'forward':forward,'push':list(code(calls[0])[1:])}
    for literal,member in [('if-match','required'),('if-none-match','excluded')]:
        i=unique(literal)
        load,string,eq,branch=rows[i-1:i+3]
        if (load['name']!='ldarg.1' or string['name']!='ldstr'
            or eq['symbol']!='System.String::Boolean op_Equality(System.String, System.String)'
            or eq['name']!='call' or branch['name'] not in ('brtrue','brtrue.s')):
            raise ValueError('unexpected header comparison')
        straight([string,eq,branch],load['start'])
        [target]=branch['targets']
        j=by_pc[target]
        arm=rows[j:j+5]
        straight(arm,branch['start'])
        if (arm[1]['name']!='ldflda' or arm[1]['symbol']!='FixtureApplication::Tags '+member
            or arm[-1]['symbol']!=push):
            raise ValueError('wrong condition destination')
        result[member+'Field']=list(code(arm[1])[1:])
        result[member+'Code']=list(raw[target:arm[-1]['end']])
    if result['requiredField']==result['excludedField']:
        raise ValueError('aliased condition storage')
    path.write_text('namespace TagCallerBytes\n'+''.join(
        f'def {k} : {"Nat" if isinstance(v,int) else "List Nat"} := {v}\n'
        for k,v in result.items())+'end TagCallerBytes\n')
