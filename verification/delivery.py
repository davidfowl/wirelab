"""Export the release guard and caller. Metadata validation lives in Inspect."""
from pathlib import Path
import json
import subprocess

INSPECT=Path(__file__).resolve().parent/'inspect/bin/Release/net11.0/Inspect.dll'

def extract(dll,path):
    snapshot=json.loads(subprocess.check_output(['dotnet',str(INSPECT),'delivery',str(dll)]))
    lines=['namespace DeliveryBytes']
    for key in ('caller','check','fits','error','emit','length'):
        name=key if key in ('caller','check') else key+'Token'
        data=bytes.fromhex(snapshot[key])
        if name.endswith('Token') and len(data)!=4: raise ValueError(key)
        lines.append(f'def {name} : List Nat := {list(data)}')
    path.write_text('\n'.join(lines+['end DeliveryBytes','']))
    return snapshot
